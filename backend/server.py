import asyncio
import os
import re
from contextlib import suppress
from datetime import timedelta
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, BackgroundTasks, Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator
from pymongo import ASCENDING, DESCENDING, IndexModel
from pymongo.errors import DuplicateKeyError
from starlette.middleware.cors import CORSMiddleware

try:
    from backend.core import actor_of, audit, client, db, env, iso, log, new_id, now_utc, parse_iso
    from backend.clerk_auth import clerk_router
    from backend.authz import (ENV, IN_ENV, RANK, ROLE_LABELS, ROLES, RETIRED_ROLES, current_member, effective_role,
                               require_admin, require_staff)
    from backend.generation import create_job, next_hour_slot, run_job_safely
    from backend.scheduler import delete_schedule, next_update_text, run_due, run_scheduled, sync_schedule, tz_label, upcoming_runs
    from backend.script_writer import content_mix, estimate_seconds, word_count
    from backend import audio as audio_svc
    from backend.dma_catalog import BY_SLUG, CATALOG, starter_areas
    from backend.road_suggest import suggest_roads
    from backend.providers import describe_http_error
    from backend.place_search import suggest_places
    from backend.script_pdf import render_pdf
except ModuleNotFoundError:
    from dma_catalog import BY_SLUG, CATALOG, starter_areas
    from road_suggest import suggest_roads
    from providers import describe_http_error
    from place_search import suggest_places
    from script_pdf import render_pdf
    from core import actor_of, audit, client, db, env, iso, log, new_id, now_utc, parse_iso
    from clerk_auth import clerk_router
    from authz import (ENV, IN_ENV, RANK, ROLE_LABELS, ROLES, RETIRED_ROLES, current_member, effective_role,
                       require_admin, require_staff)
    from generation import create_job, next_hour_slot, run_job_safely
    from scheduler import delete_schedule, next_update_text, run_due, run_scheduled, sync_schedule, tz_label, upcoming_runs
    from script_writer import content_mix, estimate_seconds, word_count
    import audio as audio_svc

INDEXES: dict[str, list[IndexModel]] = {
    "users": [IndexModel([("user_id", ASCENDING)], name="user_id", unique=True), IndexModel([("email", ASCENDING)], name="email")],
    "invites": [IndexModel([("email", ASCENDING), ("env", ASCENDING)], name="email_env", unique=True)],
    "dmas": [IndexModel([("id", ASCENDING)], name="id", unique=True)],
    "cron_runs": [IndexModel([("run_id", ASCENDING)], name="run_id", unique=True)],
    "scripts": [
        IndexModel([("id", ASCENDING)], name="id", unique=True),
        IndexModel([("idempotency_key", ASCENDING)], name="idem", unique=True,
                   partialFilterExpression={"idempotency_key": {"$type": "string"}}),
        IndexModel([("dma_id", ASCENDING), ("broadcast_time", DESCENDING)], name="dma_slot"),
        IndexModel([("broadcast_time", DESCENDING)], name="slot_desc"),
        IndexModel([("created_at", DESCENDING)], name="created_desc"),
        IndexModel([("job_id", ASCENDING)], name="job_id"),
    ],
    "generation_jobs": [
        IndexModel([("id", ASCENDING)], name="id", unique=True),
        IndexModel([("idempotency_key", ASCENDING)], name="idem", unique=True,
                   partialFilterExpression={"idempotency_key": {"$type": "string"}}),
        IndexModel([("created_at", DESCENDING)], name="created_desc"),
        IndexModel([("requested_by.user_id", ASCENDING), ("type", ASCENDING), ("created_at", DESCENDING)], name="rate"),
    ],
    "audit_logs": [IndexModel([("entity_id", ASCENDING), ("ts", DESCENDING)], name="entity_ts"),
                   IndexModel([("ts", DESCENDING)], name="ts_desc")],
}


async def ensure_indexes() -> None:
    for collection, models in INDEXES.items():
        for model in models:
            try:
                await db[collection].create_indexes([model])
            except Exception as exc:
                log.error("ensure_indexes(%s.%s): %s", collection, model.document["name"], exc)


app = FastAPI(title="AirDesk Traffic & Weather")
api = APIRouter(prefix="/api")
RATE_LIMIT = (int(env("MANUAL_RATE_LIMIT_COUNT", "10")), int(env("MANUAL_RATE_LIMIT_MINUTES", "10")))
DEFAULT_SCHEDULE = {"enabled": False, "days": list(range(7)), "hours": list(range(5, 21)), "lead_minutes": 15, "duration": 60}


# ---------- input models ----------
def _clean_list(v: list[str]) -> list[str]:
    out = [s.strip()[:120] for s in v if s and s.strip()]
    if len(out) > 60:
        raise ValueError("too many entries (max 60)")
    return out


class BBox(BaseModel):
    west: float = Field(ge=-180, le=180)
    south: float = Field(ge=-90, le=90)
    east: float = Field(ge=-180, le=180)
    north: float = Field(ge=-90, le=90)

    @model_validator(mode="after")
    def check(self):
        if self.west >= self.east or self.south >= self.north:
            raise ValueError("bounding box must have west < east and south < north")
        return self


class CoverageArea(BaseModel):
    id: str | None = Field(default=None, max_length=40)
    name: str = Field(min_length=1, max_length=80)
    geometry: Literal["circle", "bbox", "corridor"] = "circle"
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    radius_m: int = Field(default=15000, ge=500, le=100000)
    bbox: BBox | None = None
    corridor_polyline: str | None = Field(default=None, max_length=8000)
    corridor_width_m: int = Field(default=500, ge=50, le=5000)
    roads: list[str] = []
    cities: list[str] = []
    neighborhoods: list[str] = []
    is_default: bool = True

    _lists = field_validator("roads", "cities", "neighborhoods")(_clean_list)

    @model_validator(mode="after")
    def check(self):
        if self.geometry == "bbox" and not self.bbox:
            raise ValueError(f"{self.name}: bounding box coordinates are required")
        if self.geometry == "corridor" and not (self.corridor_polyline or "").strip():
            raise ValueError(f"{self.name}: a HERE flexible-polyline corridor is required")
        return self


class Pronunciation(BaseModel):
    term: str = Field(min_length=1, max_length=60)
    say: str = Field(min_length=1, max_length=80)


DEFAULT_VOICES = {"en_male": "8GmsjNWRZ3Rk8VmRpvBZ", "ml_male": "8GmsjNWRZ3Rk8VmRpvBZ",
                  "en_female": "1FmDfZG0Nx2dCk793S1a", "ml_female": "1FmDfZG0Nx2dCk793S1a"}


class Voices(BaseModel):
    en_male: str | None = Field(default=None, max_length=64)
    en_female: str | None = Field(default=None, max_length=64)
    ml_male: str | None = Field(default=None, max_length=64)
    ml_female: str | None = Field(default=None, max_length=64)


class AudioIn(BaseModel):
    reader: Literal["male", "female"] = "male"
    format: Literal["duo", "solo"] = "duo"


DEFAULT_VOICE_CHOICE = {"en": "female", "ml": "female"}


class DefaultVoices(BaseModel):
    en: Literal["male", "female"] = "female"
    ml: Literal["male", "female"] = "female"


class MixIn(BaseModel):
    traffic: int = Field(ge=0, le=8)
    weather: int = Field(ge=0, le=4)
    news: int = Field(ge=0, le=4)


class Sections(BaseModel):
    traffic: bool = True
    weather: bool = True
    news: bool = True

    @model_validator(mode="after")
    def any_on(self):
        if not (self.traffic or self.weather or self.news):
            raise ValueError("choose at least one of traffic, weather or local news")
        return self


class DmaIn(BaseModel):
    dma_id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{1,39}$")
    name: str = Field(min_length=2, max_length=100)
    timezone: str
    station_name: str = Field(default="", max_length=80)
    coverage_areas: list[CoverageArea] = Field(min_length=1, max_length=25)
    languages: list[Literal["en", "ml"]] = Field(min_length=1)
    station_style: str = Field(default="", max_length=2000)
    pronunciation_notes: str = Field(default="", max_length=2000)
    sign_off: str = Field(default="", max_length=200)
    incoming_host: str = Field(default="", max_length=40)
    outgoing_host: str = Field(default="", max_length=40)
    news_attribution: bool = False
    units: Literal["imperial", "metric"] = "imperial"
    default_duration: Literal[60, 90, 120, 150] = 60
    voices: Voices = Voices()
    default_voices: DefaultVoices = DefaultVoices()
    content_mix: dict[Literal["60", "90", "120", "150"], MixIn] = Field(default_factory=dict)
    news_sources: list[str] = Field(default_factory=list, max_length=40)
    pronunciations: list[Pronunciation] = Field(default_factory=list, max_length=100)

    @field_validator("incoming_host", "outgoing_host")
    @classmethod
    def strip_host(cls, v):
        return v.strip()

    @field_validator("timezone")
    @classmethod
    def tz(cls, v):
        try:
            ZoneInfo(v)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("must be a valid IANA time zone, e.g. America/Chicago")
        return v

    @field_validator("languages")
    @classmethod
    def uniq(cls, v):
        return sorted(set(v))


class ScheduleIn(BaseModel):
    enabled: bool
    days: list[int] = Field(min_length=1)
    hours: list[int] = Field(min_length=1)
    lead_minutes: int = Field(default=15, ge=5, le=55)
    duration: Literal[60, 90, 120, 150] = 60

    @field_validator("days")
    @classmethod
    def days_ok(cls, v):
        if any(d < 0 or d > 6 for d in v):
            raise ValueError("days are 0 (Mon) to 6 (Sun)")
        return sorted(set(v))

    @field_validator("hours")
    @classmethod
    def hours_ok(cls, v):
        if any(h < 0 or h > 23 for h in v):
            raise ValueError("hours are 0-23")
        return sorted(set(v))


class GenerateIn(BaseModel):
    dma_id: str = Field(max_length=40)
    coverage_area_ids: list[str] = Field(default=[], max_length=25)
    language: Literal["en", "ml"]
    duration: Literal[60, 90, 120, 150]
    incoming_host: str | None = Field(default=None, max_length=40)
    outgoing_host: str | None = Field(default=None, max_length=40)
    attribution: bool | None = None
    voice: Literal["male", "female"] | None = None
    sections: Sections = Sections()


class EditIn(BaseModel):
    edited_text: str = Field(min_length=1, max_length=6000)


class RewriteIn(BaseModel):
    fact_ids: list[str] = Field(min_length=1, max_length=60)


class RoleIn(BaseModel):
    role: str


class InviteIn(BaseModel):
    email: EmailStr
    role: Literal["admin", "producer"] = "producer"


# ---------- helpers ----------
async def get_dma(dma_id: str) -> dict:
    dma = await db.dmas.find_one({"id": dma_id}, {"_id": 0})
    if not dma:
        raise HTTPException(404, "DMA not found")
    return dma


async def get_script(script_id: str) -> dict:
    s = await db.scripts.find_one({"id": script_id}, {"_id": 0})
    if not s:
        raise HTTPException(404, "Script not found")
    return s


def dma_view(dma: dict) -> dict:
    enabled = bool((dma.get("schedule") or {}).get("enabled"))
    return {**dma, "next_runs": upcoming_runs(dma, 6), "timezone_label": tz_label(dma["timezone"]),
            "next_update": next_update_text(dma), "default_voices": {**DEFAULT_VOICE_CHOICE, **(dma.get("default_voices") or {})},
            "content_mix": {k: content_mix(int(k), dma.get("content_mix")) for k in ("60", "90", "120", "150")},
            "schedule_status": {"state": "active" if enabled else "paused", "active": enabled, "message": next_update_text(dma)}}


def board_status(s: dict) -> str:
    st = s["status"]
    if st in ("read", "failed", "superseded"):
        return st
    if st == "approved":
        return "ready"
    now = now_utc()
    slot = parse_iso(s["broadcast_time"])
    if st == "generating" and now - (parse_iso(s["created_at"]) or now) > timedelta(minutes=5):
        return "delayed"
    if slot and slot - now < timedelta(minutes=5):
        return "delayed"
    return "pending"


SUMMARY_KEYS = ["id", "dma_id", "dma_name", "language", "duration", "broadcast_time", "broadcast_local", "timezone", "status",
                "headline", "estimated_seconds", "trigger", "generated_at", "created_at", "generated_by", "edited_by",
                "edited_at", "approved_by", "approved_at", "read_by", "read_at", "coverage_area_names", "error", "job_id"]


def summary(s: dict) -> dict:
    out = {k: s.get(k) for k in SUMMARY_KEYS}
    out["board_status"] = board_status(s)
    ps = s.get("provider_status") or {}
    out["stale"] = any((ps.get(p) or {}).get("stale") for p in ("traffic", "weather"))
    out["provider_issue"] = bool(ps) and any(not (ps.get(p) or {}).get("ok", True) for p in ("traffic", "weather", "news"))
    a = s.get("audio") or {}
    out["audio_status"] = ("outdated" if a.get("outdated") and a.get("status") == "ready" else a.get("status")) if a else None
    out["audio_error"] = a.get("error") if a.get("status") == "failed" else None
    return out


async def enforce_rate_limit(member: dict) -> None:
    count, minutes = RATE_LIMIT
    since = iso(now_utc() - timedelta(minutes=minutes))
    n = await db.generation_jobs.count_documents({"requested_by.user_id": member["user_id"], "type": "manual",
                                                  "created_at": {"$gte": since}})
    if n >= count:
        raise HTTPException(429, f"Rate limit: at most {count} manual generations per {minutes} minutes. Try again shortly.")


# ---------- identity & config ----------
@api.get("/me")
async def me(member: dict = Depends(current_member)):
    return {"user_id": member["user_id"], "email": member.get("email"), "name": member.get("name"),
            "role": member["role"], "role_label": ROLE_LABELS[member["role"]]}


@api.get("/config/status")
async def config_status(member: dict = Depends(require_staff)):
    return {
        "openai_configured": bool(env("OPENAI_API_KEY") and env("OPENAI_MODEL")),
        "openai_model": env("OPENAI_MODEL") or None,
        "here_configured": bool(env("HERE_API_KEY")),
        "auto_scheduling": True,
        "audio_enabled": audio_svc.audio_enabled(),
        "audio_storage": "s3" if env("AUDIO_S3_BUCKET") else "database",
        "rate_limit": {"count": RATE_LIMIT[0], "minutes": RATE_LIMIT[1]},
    }


# ---------- users & invites ----------
@api.get("/users")
async def list_users(admin: dict = Depends(require_admin)):
    people = await db.users.find({**IN_ENV, "removed": {"$ne": True}}, {"_id": 0}).sort("created_at", -1).to_list(1000)
    return {"roles": [{"id": r, "label": ROLE_LABELS[r]} for r in ROLES if RANK[r] <= RANK[admin["role"]]],
            "users": [{**p, "role": effective_role(p.get("role"))} for p in people]}


@api.patch("/users/{user_id}/role")
async def set_role(user_id: str, body: RoleIn, admin: dict = Depends(require_admin)):
    if body.role not in ROLES or RANK[body.role] > RANK[admin["role"]]:
        raise HTTPException(403, "Not allowed")
    target = await db.users.find_one({"user_id": user_id, **IN_ENV}, {"_id": 0})
    if target is None:
        raise HTTPException(404, "Not found")
    if (effective_role(target.get("role")) == "admin" and body.role != "admin"
            and await db.users.count_documents({"role": "admin", **IN_ENV}) <= 1):
        raise HTTPException(409, "Keep at least one admin")
    await db.users.update_one({"user_id": user_id}, {"$set": {"role": body.role}})
    if body.role == "pending" and target.get("email"):
        await db.invites.update_many({"email": target["email"], **IN_ENV}, {"$set": {"status": "revoked"}})
    await audit(actor_of(admin), "user.role_changed", "user", user_id, {"from": target.get("role"), "to": body.role})
    return {"user_id": user_id, "role": body.role}


@api.delete("/users/{user_id}")
async def remove_user(user_id: str, admin: dict = Depends(require_admin)):
    if user_id == admin["user_id"]:
        raise HTTPException(409, "You can't delete yourself")
    target = await db.users.find_one({"user_id": user_id, **IN_ENV}, {"_id": 0})
    if target is None:
        raise HTTPException(404, "Not found")
    if effective_role(target.get("role")) == "admin" and await db.users.count_documents({"role": "admin", **IN_ENV}) <= 1:
        raise HTTPException(409, "Keep at least one admin")
    await db.users.update_one({"user_id": user_id}, {"$set": {"removed": True, "role": "pending", "removed_at": iso()}})
    if target.get("email"):
        await db.invites.update_many({"email": target["email"], "status": "pending", **IN_ENV}, {"$set": {"status": "revoked"}})
    await audit(actor_of(admin), "user.deleted", "user", user_id, {"email": target.get("email"), "role": target.get("role")})
    return {"ok": True}


@api.get("/invites")
async def list_invites(admin: dict = Depends(require_admin)):
    return await db.invites.find(IN_ENV, {"_id": 0}).sort("created_at", -1).to_list(500)


@api.post("/invites")
async def create_invite(body: InviteIn, admin: dict = Depends(require_admin)):
    email = body.email.lower()
    if await db.users.find_one({"email": email, "role": {"$in": ["admin", "producer"]}, **IN_ENV}):
        raise HTTPException(409, "This person already has access")
    doc = {"id": new_id("inv_"), "email": email, "role": body.role, "status": "pending", "env": ENV,
           "created_at": iso(), "invited_by": actor_of(admin)}
    await db.invites.update_one({"email": email, "env": ENV}, {"$set": doc}, upsert=True)
    await db.users.update_many({"email": email, "removed": True}, {"$unset": {"removed": "", "removed_at": ""}})
    await audit(actor_of(admin), "invite.created", "invite", doc["id"], {"email": email, "role": body.role})
    return doc


@api.delete("/invites/{invite_id}")
async def revoke_invite(invite_id: str, admin: dict = Depends(require_admin)):
    res = await db.invites.update_one({"id": invite_id, "status": "pending", **IN_ENV}, {"$set": {"status": "revoked"}})
    if res.matched_count == 0:
        raise HTTPException(404, "Not found")
    await audit(actor_of(admin), "invite.revoked", "invite", invite_id)
    return {"ok": True}


# ---------- DMAs ----------
@api.get("/dmas")
async def list_dmas(member: dict = Depends(require_staff)):
    dmas = await db.dmas.find({}, {"_id": 0}).sort("name", 1).to_list(500)
    return [dma_view(d) for d in dmas]


@api.get("/dma-catalog")
async def dma_catalog(member: dict = Depends(require_staff)):
    configured = {d.get("catalog_slug") or d["id"]: d["id"] async for d in db.dmas.find({}, {"_id": 0, "id": 1, "catalog_slug": 1})}
    return [{**{k: d[k] for k in ("slug", "rank", "name", "state", "principal_city", "timezone")},
             "configured_id": configured.get(d["slug"])} for d in CATALOG]


@api.post("/dma-catalog/{slug}/setup", status_code=201)
async def setup_from_catalog(slug: str, admin: dict = Depends(require_admin)):
    entry = BY_SLUG.get(slug)
    if not entry:
        raise HTTPException(404, "Unknown market")
    existing = await db.dmas.find_one({"$or": [{"id": slug}, {"catalog_slug": slug}]}, {"_id": 0, "id": 1})
    if existing:
        return dma_view(await get_dma(existing["id"]))
    areas = await starter_areas(entry)
    doc = {"id": slug, "catalog_slug": slug, "name": f"{entry['name']}, {entry['state']}" if ", " not in entry["name"] else entry["name"],
           "timezone": entry["timezone"], "station_name": "", "languages": ["en", "ml"], "units": "imperial",
           "default_duration": 60, "station_style": "", "pronunciation_notes": "", "sign_off": "", "voices": dict(DEFAULT_VOICES), "default_voices": dict(DEFAULT_VOICE_CHOICE),
           "coverage_areas": areas, "starter_setup": True, "schedule": dict(DEFAULT_SCHEDULE), "created_at": iso(), "updated_at": iso(),
           "schedule_status": {"state": "paused", "active": False, "message": "Automatic generation is off."}}
    try:
        await db.dmas.insert_one(dict(doc))
    except DuplicateKeyError:
        pass
    await audit(actor_of(admin), "dma.created_from_catalog", "dma", slug, {"areas": [a["name"] for a in areas]})
    return dma_view(await get_dma(slug))


@api.get("/places/suggest")
async def places_suggest(q: str = Query(min_length=2, max_length=80), lat: float | None = Query(None, ge=-90, le=90),
                         lng: float | None = Query(None, ge=-180, le=180), admin: dict = Depends(require_admin)):
    """Cities, neighborhoods and counties near the market, for the coverage-area name box."""
    try:
        return await suggest_places(q, (lat, lng) if lat is not None and lng is not None else None)
    except Exception as exc:
        raise HTTPException(502, describe_http_error("HERE Autosuggest", exc))


@api.post("/coverage/suggest-roads")
async def suggest_area_roads(area: CoverageArea, admin: dict = Depends(require_admin)):
    """Major roads inside an (unsaved) coverage area, from live HERE flow data."""
    try:
        roads = await suggest_roads(area.model_dump())
    except Exception as exc:
        raise HTTPException(502, describe_http_error("HERE Traffic v7 /flow", exc))
    return {"roads": roads, "source": "HERE Traffic v7 flow (major roads)"}


@api.get("/dmas/{dma_id}")
async def read_dma(dma_id: str, member: dict = Depends(require_staff)):
    return dma_view(await get_dma(dma_id))


def _dma_fields(body: DmaIn) -> dict:
    data = body.model_dump()
    data["id"] = data.pop("dma_id")
    seen = set()
    for a in data["coverage_areas"]:
        if not a.get("id") or a["id"] in seen:
            a["id"] = new_id("area_")
        seen.add(a["id"])
    return data


@api.post("/dmas", status_code=201)
async def create_dma(body: DmaIn, admin: dict = Depends(require_admin)):
    data = _dma_fields(body)
    doc = {**data, "schedule": dict(DEFAULT_SCHEDULE), "created_at": iso(), "updated_at": iso(),
           "schedule_status": {"state": "paused", "active": False, "message": "Automatic generation is off."}}
    try:
        await db.dmas.insert_one(dict(doc))
    except DuplicateKeyError:
        raise HTTPException(409, "A DMA with this ID already exists")
    await audit(actor_of(admin), "dma.created", "dma", doc["id"], {"name": doc["name"]})
    return dma_view(await get_dma(doc["id"]))


@api.put("/dmas/{dma_id}")
async def update_dma(dma_id: str, body: DmaIn, admin: dict = Depends(require_admin)):
    existing = await get_dma(dma_id)
    if body.dma_id != dma_id:
        raise HTTPException(400, "DMA ID cannot be changed")
    data = _dma_fields(body)
    await db.dmas.update_one({"id": dma_id}, {"$set": {**data, "updated_at": iso()}})
    dma = await get_dma(dma_id)
    if existing.get("timezone") != dma["timezone"] and (dma.get("schedule") or {}).get("enabled"):
        status = await sync_schedule(dma)
        await db.dmas.update_one({"id": dma_id}, {"$set": {"schedule_status": status}})
    await audit(actor_of(admin), "dma.updated", "dma", dma_id, {"name": dma["name"]})
    return dma_view(await get_dma(dma_id))


@api.delete("/dmas/{dma_id}")
async def remove_dma(dma_id: str, admin: dict = Depends(require_admin)):
    await get_dma(dma_id)
    await delete_schedule(dma_id)
    await db.dmas.delete_one({"id": dma_id})
    await audit(actor_of(admin), "dma.deleted", "dma", dma_id)
    return {"ok": True}


@api.put("/dmas/{dma_id}/schedule")
async def update_schedule(dma_id: str, body: ScheduleIn, admin: dict = Depends(require_admin)):
    dma = await get_dma(dma_id)
    dma["schedule"] = body.model_dump()
    status = await sync_schedule(dma)
    await db.dmas.update_one({"id": dma_id}, {"$set": {"schedule": dma["schedule"], "default_duration": body.duration,
                                                    "schedule_status": status, "updated_at": iso()}})
    await audit(actor_of(admin), "schedule.enabled" if body.enabled else "schedule.paused", "dma", dma_id,
                {**dma["schedule"], "aws_state": status["state"]})
    return dma_view(await get_dma(dma_id))


@api.post("/dmas/{dma_id}/schedule/test-run")
async def schedule_test_run(dma_id: str, background: BackgroundTasks, admin: dict = Depends(require_admin)):
    """Runs the exact worker code path in-process for the next slot (all enabled languages)."""
    dma = await get_dma(dma_id)
    lead = (dma.get("schedule") or {}).get("lead_minutes", 15)
    run_at = next_hour_slot(dma["timezone"]) - timedelta(minutes=lead)
    await audit(actor_of(admin), "schedule.test_run", "dma", dma_id, {"slot_run_at": iso(run_at)})
    background.add_task(run_scheduled, dma_id, iso(run_at), lead, actor_of(admin), True)
    return {"ok": True, "message": "Worker test run started for the next slot. Check History & Jobs."}


# ---------- generation & jobs ----------
@api.post("/generate", status_code=202)
async def generate_now(body: GenerateIn, member: dict = Depends(require_staff)):
    dma = await get_dma(body.dma_id)
    if body.language not in dma.get("languages", []):
        raise HTTPException(400, f"Language '{body.language}' is not enabled for this DMA")
    valid = {a["id"] for a in dma.get("coverage_areas", [])}
    if any(a not in valid for a in body.coverage_area_ids):
        raise HTTPException(400, "Unknown coverage area for this DMA")
    await enforce_rate_limit(member)
    options = {"incoming_host": (body.incoming_host if body.incoming_host is not None else dma.get("incoming_host") or "").strip(),
               "outgoing_host": (body.outgoing_host if body.outgoing_host is not None else dma.get("outgoing_host") or "").strip(),
               "attribution": body.attribution if body.attribution is not None else bool(dma.get("news_attribution")),
               "voice": body.voice or dma_view(dma)["default_voices"][body.language],
               "sections": body.sections.model_dump()}
    job, _ = await create_job(dma=dma, languages=[body.language], area_ids=body.coverage_area_ids, duration=body.duration,
                              trigger="manual", slot=next_hour_slot(dma["timezone"]), actor=actor_of(member), options=options)
    await audit(actor_of(member), "job.created", "job", job["id"], {"dma_id": dma["id"], "language": body.language})
    asyncio.create_task(run_job_safely(job["id"]))
    return job


@api.get("/jobs")
async def list_jobs(member: dict = Depends(require_staff), dma_id: str | None = Query(None, max_length=40),
                    status: Literal["queued", "running", "succeeded", "partial", "failed", "skipped"] | None = None,
                    type: Literal["manual", "scheduled"] | None = None, date_from: str | None = Query(None, max_length=40),
                    date_to: str | None = Query(None, max_length=40),
                    limit: int = Query(100, ge=1, le=500)):
    q: dict = {}
    if dma_id:
        q["dma_id"] = dma_id
    if status:
        q["status"] = status
    if type:
        q["type"] = type
    if date_from or date_to:
        q["broadcast_time"] = {k: v for k, v in (("$gte", date_from), ("$lte", date_to)) if v}
    return await db.generation_jobs.find(q, {"_id": 0, "fixed_facts": 0}).sort("created_at", -1).limit(limit).to_list(limit)


@api.get("/jobs/{job_id}")
async def read_job(job_id: str, member: dict = Depends(require_staff)):
    job = await db.generation_jobs.find_one({"id": job_id}, {"_id": 0, "fixed_facts": 0})
    if not job:
        raise HTTPException(404, "Job not found")
    return job


# ---------- scripts ----------
@api.get("/scripts")
async def list_scripts(member: dict = Depends(require_staff), dma_id: str | None = Query(None, max_length=40),
                       language: Literal["en", "ml"] | None = None,
                       status: Literal["generating", "ready_for_review", "approved", "read", "failed", "superseded"] | None = None,
                       date_from: str | None = Query(None, max_length=40), date_to: str | None = Query(None, max_length=40),
                       q: str | None = Query(None, max_length=100), limit: int = Query(100, ge=1, le=500)):
    query: dict = {}
    if dma_id:
        query["dma_id"] = dma_id
    if language:
        query["language"] = language
    if status:
        query["status"] = status
    if date_from or date_to:
        query["broadcast_time"] = {k: v for k, v in (("$gte", date_from), ("$lte", date_to)) if v}
    if q:
        import re as _re
        rx = {"$regex": _re.escape(q), "$options": "i"}
        query["$or"] = [{"headline": rx}, {"original_text": rx}, {"edited_text": rx}, {"coverage_area_names": rx}]
    docs = await db.scripts.find(query, {"_id": 0}).sort("broadcast_time", -1).limit(limit).to_list(limit)
    return [summary(d) for d in docs]


@api.get("/dashboard")
async def dashboard(member: dict = Depends(require_staff)):
    since = iso(now_utc() - timedelta(hours=12))
    docs = await db.scripts.find({"broadcast_time": {"$gte": since}, "status": {"$ne": "superseded"}}, {"_id": 0}) \
        .sort("broadcast_time", 1).to_list(300)
    dmas = await db.dmas.find({}, {"_id": 0}).sort("name", 1).to_list(200)
    scripts = [summary(d) for d in docs]
    counts = {k: sum(1 for s in scripts if s["board_status"] == k) for k in ("ready", "pending", "delayed", "failed", "read")}
    return {"dmas": [{"id": d["id"], "name": d["name"], "timezone": d["timezone"], "languages": d.get("languages", []),
                      "schedule": d.get("schedule"), "schedule_status": dma_view(d)["schedule_status"], "next_update": next_update_text(d),
                      "next_runs": upcoming_runs(d, 2)} for d in dmas],
            "scripts": scripts, "counts": counts, "now": iso()}


@api.get("/scripts/{script_id}")
async def read_script(script_id: str, member: dict = Depends(require_staff)):
    s = await get_script(script_id)
    history = await db.audit_logs.find({"entity_id": script_id}, {"_id": 0}).sort("ts", -1).to_list(100)
    job = await db.generation_jobs.find_one({"id": s.get("job_id")}, {"_id": 0}) if s.get("job_id") else None
    return {**s, "board_status": board_status(s), "history": history, "job": job,
            "audio_enabled": audio_svc.audio_enabled()}


@api.patch("/scripts/{script_id}")
async def edit_script(script_id: str, body: EditIn, member: dict = Depends(require_staff)):
    s = await get_script(script_id)
    if s["status"] in ("generating", "failed", "superseded", "read"):
        raise HTTPException(409, f"Scripts in status '{s['status']}' cannot be edited")
    text = body.edited_text.strip()
    update = {"edited_text": text, "edited_by": actor_of(member), "edited_at": iso(),
              "estimated_seconds": estimate_seconds(text, s["language"])}
    if s["status"] == "approved":
        update |= {"status": "ready_for_review", "approved_by": None, "approved_at": None}
    if (s.get("audio") or {}).get("status") == "ready":
        update["audio.outdated"] = True
    await db.scripts.update_one({"id": script_id}, {"$set": update})
    await audit(actor_of(member), "script.edited", "script", script_id,
                {"words": word_count(text), "approval_reset": s["status"] == "approved"})
    return await read_script(script_id, member)


@api.post("/scripts/{script_id}/approve")
async def approve_script(script_id: str, member: dict = Depends(require_staff)):
    s = await get_script(script_id)
    if s["status"] != "ready_for_review":
        raise HTTPException(409, f"Only scripts ready for review can be approved (current: {s['status']})")
    await db.scripts.update_one({"id": script_id}, {"$set": {"status": "approved", "approved_by": actor_of(member),
                                                             "approved_at": iso()}})
    await audit(actor_of(member), "script.approved", "script", script_id)
    return await read_script(script_id, member)


@api.post("/scripts/{script_id}/read")
async def mark_read(script_id: str, member: dict = Depends(require_staff)):
    s = await get_script(script_id)
    if s["status"] not in ("ready_for_review", "approved"):
        raise HTTPException(409, f"This script can't be marked as read (current: {s['status']})")
    await db.scripts.update_one({"id": script_id}, {"$set": {"status": "read", "read_by": actor_of(member), "read_at": iso()}})
    await audit(actor_of(member), "script.marked_read", "script", script_id)
    return await read_script(script_id, member)


@api.post("/scripts/{script_id}/regenerate", status_code=202)
async def regenerate(script_id: str, member: dict = Depends(require_staff)):
    s = await get_script(script_id)
    if s["status"] in ("generating", "read", "superseded"):
        raise HTTPException(409, f"Cannot regenerate a script in status '{s['status']}'")
    dma = await get_dma(s["dma_id"])
    await enforce_rate_limit(member)
    slot = parse_iso(s["broadcast_time"])
    if slot < now_utc():
        slot = next_hour_slot(dma["timezone"])
    job, _ = await create_job(dma=dma, languages=[s["language"]], area_ids=s.get("coverage_area_ids"), duration=s["duration"],
                              trigger="manual", slot=slot, actor=actor_of(member), regenerated_from=script_id,
                              options=s.get("options"))
    await audit(actor_of(member), "script.regenerate_requested", "script", script_id, {"job_id": job["id"]})
    asyncio.create_task(run_job_safely(job["id"]))
    return job


@api.get("/scripts/{script_id}/pdf")
async def script_pdf(script_id: str, member: dict = Depends(require_staff)):
    s = await get_script(script_id)
    if not (s.get("edited_text") or s.get("original_text")):
        raise HTTPException(409, "This script has no text to download")
    from starlette.concurrency import run_in_threadpool
    pdf = await run_in_threadpool(render_pdf, s)
    local = parse_iso(s["broadcast_time"]).astimezone(ZoneInfo(s["timezone"]))
    name = f"{s['dma_id']}_{local.strftime('%Y-%m-%d_%H%M')}_{s['language']}.pdf"
    await audit(actor_of(member), "script.pdf_downloaded", "script", script_id)
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{name}"'})


@api.get("/audio/voices")
async def audio_voices(admin: dict = Depends(require_admin)):
    if not env("ELEVENLABS_API_KEY"):
        return {"configured": False, "voices": []}
    try:
        defaults = {f"{l}_{g}": audio_svc.voice_for({}, l, g) or None for l in ("en", "ml") for g in ("male", "female")}
        return {"configured": True, "voices": await audio_svc.list_voices(), "defaults": defaults}
    except Exception as exc:
        raise HTTPException(502, f"ElevenLabs voices could not be loaded: {type(exc).__name__}")


@api.get("/audio/voice-options")
async def voice_options(member: dict = Depends(require_staff)):
    """Female/Male choices per language, only where a voice is actually set up."""
    if not audio_svc.audio_enabled():
        return {"configured": False, "languages": {}}
    try:
        names = {v["voice_id"]: v["name"].split(" - ")[0] for v in await audio_svc.list_voices()}
    except Exception:
        names = {}
    out = {}
    for lang in ("en", "ml"):
        out[lang] = [{"gender": g, "label": g.title(), "name": names.get(audio_svc.voice_for({}, lang, g))}
                     for g in ("female", "male") if audio_svc.voice_for({}, lang, g) and (not names or audio_svc.voice_for({}, lang, g) in names)]
    return {"configured": True, "languages": out}


@api.get("/audio/sample")
async def voice_sample(language: Literal["en", "ml"], gender: Literal["male", "female"], member: dict = Depends(require_staff)):
    if not audio_svc.audio_enabled():
        raise HTTPException(400, "Voice samples need audio to be switched on.")
    try:
        mp3 = await audio_svc.voice_sample(language, gender)
    except Exception as exc:
        raise HTTPException(502, f"The voice sample could not be made right now ({type(exc).__name__}).")
    return Response(mp3, media_type="audio/mpeg", headers={"Cache-Control": "private, max-age=86400"})


@api.post("/cron/tick")
async def cron_tick(request: Request):
    # Cron endpoints must ack 2xx immediately; enqueue/background the actual work.
    import hmac
    auth = request.headers.get("authorization") or ""
    secret = env("WEBHOOK_CRON_SECRET")
    if not secret or not auth.startswith("Bearer ") or not hmac.compare_digest(auth[7:], secret):
        raise HTTPException(401, "Unauthorized")
    try:
        body = await request.json()
    except Exception:
        body = None
    if body is not None and not isinstance(body, dict):
        raise HTTPException(400, "Invalid body")
    run_id = request.headers.get("x-webhook-id") or (body or {}).get("run_id") or new_id("tick_")
    try:
        await db.cron_runs.insert_one({"run_id": run_id, "received_at": iso()})
    except DuplicateKeyError:
        return {"ok": True, "duplicate": True}
    asyncio.create_task(_tick(run_id))
    return {"ok": True}


async def _tick(run_id: str) -> None:
    try:
        results = await run_due()
        await db.cron_runs.update_one({"run_id": run_id}, {"$set": {"finished_at": iso(), "results": results}})
    except Exception as exc:
        log.exception("cron tick failed")
        await db.cron_runs.update_one({"run_id": run_id}, {"$set": {"finished_at": iso(), "error": type(exc).__name__}})


@api.post("/scripts/{script_id}/rewrite", status_code=202)
async def rewrite_with_facts(script_id: str, body: RewriteIn, member: dict = Depends(require_staff)):
    """Rewrite using exactly the facts the producer ticked (from this script's sources, not re-fetched)."""
    s = await get_script(script_id)
    if s["status"] in ("generating", "read", "superseded"):
        raise HTTPException(409, f"Cannot rewrite a script in status '{s['status']}'")
    by_id = {f["id"]: f for f in s.get("facts") or []}
    unknown = [i for i in body.fact_ids if i not in by_id]
    if unknown:
        raise HTTPException(400, f"Unknown source facts: {', '.join(unknown)}")
    dma = await get_dma(s["dma_id"])
    await enforce_rate_limit(member)
    slot = parse_iso(s["broadcast_time"])
    if slot < now_utc():
        slot = next_hour_slot(dma["timezone"])
    fixed = {"facts": s.get("facts") or [], "required": list(dict.fromkeys(body.fact_ids)), "provider_status": s.get("provider_status")}
    job, _ = await create_job(dma=dma, languages=[s["language"]], area_ids=s.get("coverage_area_ids"), duration=s["duration"],
                              trigger="manual", slot=slot, actor=actor_of(member), regenerated_from=script_id, fixed_facts=fixed,
                              options=s.get("options"))
    await audit(actor_of(member), "script.rewrite_requested", "script", script_id, {"job_id": job["id"], "fact_ids": body.fact_ids})
    asyncio.create_task(run_job_safely(job["id"]))
    return {k: v for k, v in job.items() if k != "fixed_facts"}


@api.post("/scripts/{script_id}/audio", status_code=202)
async def request_audio(script_id: str, background: BackgroundTasks, body: AudioIn | None = None,
                        member: dict = Depends(require_staff)):
    body = body or AudioIn()
    if not audio_svc.audio_enabled():
        raise HTTPException(400, "Audio preview is disabled. An admin must set ELEVENLABS_ENABLED=true and add an ElevenLabs API key.")
    s = await get_script(script_id)
    if s["status"] not in ("ready_for_review", "approved", "read"):
        raise HTTPException(409, f"Audio can't be made for this script (current: {s['status']})")
    if (s.get("audio") or {}).get("status") == "generating":
        raise HTTPException(409, "Audio is already being generated")
    await db.scripts.update_one({"id": script_id}, {"$set": {"audio": {"status": "generating", "requested_at": iso(),
                                                                       "requested_by": actor_of(member), "reader": body.reader, "format": body.format}}})
    await audit(actor_of(member), "audio.requested", "script", script_id, {"reader": body.reader, "format": body.format})
    background.add_task(audio_svc.generate_audio, script_id, actor_of(member), body.reader, body.format)
    return {"status": "generating"}


@api.get("/scripts/{script_id}/audio-text")
async def audio_text(script_id: str, format: Literal["duo", "solo"] = "duo", member: dict = Depends(require_staff)):
    s = await get_script(script_id)
    dma = await db.dmas.find_one({"id": s["dma_id"]}, {"_id": 0}) or {}
    segments = audio_svc.audio_segments(s, dma, format)
    uniq = list({w["token"]: w for seg in segments for w in seg["warnings"]}.values())
    return {"segments": segments, "warnings": uniq}


@api.get("/scripts/{script_id}/audio-url")
async def audio_url(script_id: str, request: Request, download: bool = False, member: dict = Depends(require_staff)):
    s = await get_script(script_id)
    a = s.get("audio") or {}
    if a.get("status") != "ready":
        raise HTTPException(404, "No audio available")
    base = os.environ.get("PUBLIC_API_BASE") or f"{request.headers.get('x-forwarded-proto', request.url.scheme)}://{request.headers.get('x-forwarded-host') or request.url.netloc}"
    filename = None
    if download:
        slug = re.sub(r"[^A-Za-z0-9]+", "-", f"{s.get('dma_name') or s.get('dma_id', '')}-{s.get('language', '')}-{(s.get('broadcast_local') or s.get('created_at', ''))[:16]}").strip("-")
        filename = f"{slug[:120] or script_id}.mp3"
    return {"url": await audio_svc.signed_url(a, base, filename), "expires_in": audio_svc.URL_TTL_SECONDS, "filename": filename}


@api.get("/audio/stream")
async def audio_stream(request: Request, f: str, exp: int, sig: str, dl: str | None = None):
    if not audio_svc.verify_signature(f, exp, sig):
        raise HTTPException(403, "Link expired or invalid")
    try:
        stream = await audio_svc.open_gridfs(f)
    except Exception:
        raise HTTPException(404, "Not found")
    data = await stream.read()
    headers = {"Cache-Control": "private, max-age=60", "Accept-Ranges": "bytes"}
    if dl:
        safe = re.sub(r"[^A-Za-z0-9._-]+", "-", dl)[:140] or "script.mp3"
        headers["Content-Disposition"] = f'attachment; filename="{safe}"'
    size = len(data)
    m = re.fullmatch(r"bytes=(\d*)-(\d*)", request.headers.get("range", "").strip())
    if m and (m.group(1) or m.group(2)):
        if m.group(1):
            start, end = int(m.group(1)), min(int(m.group(2) or size - 1), size - 1)
        else:
            start, end = max(size - int(m.group(2)), 0), size - 1
        if start > end or start >= size:
            return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
        return Response(data[start:end + 1], status_code=206, media_type="audio/mpeg", headers=headers)
    return Response(data, media_type="audio/mpeg", headers=headers)


@api.get("/audit")
async def audit_log(admin: dict = Depends(require_admin), limit: int = Query(200, ge=1, le=1000)):
    return await db.audit_logs.find({}, {"_id": 0}).sort("ts", -1).limit(limit).to_list(limit)


app.include_router(api)
app.include_router(clerk_router)

app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=os.environ.get("CORS_ORIGINS", "*").split(","),
    allow_methods=["*"],
    allow_headers=["*"],
)

SAMPLE_DMA = {
    "id": "dfw-sample", "catalog_slug": "dallas-fort-worth-tx", "name": "Dallas–Fort Worth (sample — edit me)", "timezone": "America/Chicago",
    "station_name": "[Your Station Name]", "languages": ["en", "ml"], "units": "imperial", "default_duration": 60,
    "station_style": "Warm, upbeat, conversational morning-drive tone. Short sentences.",
    "pronunciation_notes": "LBJ = 'L-B-J'. I-35E = 'Thirty-five East'.", "sign_off": "", "voices": dict(DEFAULT_VOICES), "default_voices": dict(DEFAULT_VOICE_CHOICE),
    "coverage_areas": [
        {"id": "area_dallas", "name": "Dallas core", "geometry": "circle", "lat": 32.7767, "lng": -96.7970, "radius_m": 20000,
         "bbox": None, "corridor_polyline": None, "corridor_width_m": 500, "is_default": True,
         "roads": ["I-35E", "I-30", "I-635 (LBJ Freeway)", "US-75 (Central Expressway)"], "cities": ["Dallas"], "neighborhoods": []},
        {"id": "area_fortworth", "name": "Fort Worth core", "geometry": "circle", "lat": 32.7555, "lng": -97.3308, "radius_m": 18000,
         "bbox": None, "corridor_polyline": None, "corridor_width_m": 500, "is_default": True,
         "roads": ["I-35W", "I-30", "I-820"], "cities": ["Fort Worth"], "neighborhoods": []},
    ],
}


@app.on_event("startup")
async def startup():
    app.state.index_task = asyncio.create_task(ensure_indexes())
    await audio_svc.init_signing_key()
    for old, new in RETIRED_ROLES.items():
        await db.users.update_many({"role": old}, {"$set": {"role": new}})
    await db.dmas.update_one({"id": SAMPLE_DMA["id"], "catalog_slug": {"$exists": False}},
                             {"$set": {"catalog_slug": "dallas-fort-worth-tx"}})
    if await db.dmas.count_documents({}) == 0 and env("SEED_SAMPLE_DMA", "true").lower() == "true":
        await db.dmas.update_one({"id": SAMPLE_DMA["id"]}, {"$setOnInsert": {
            **SAMPLE_DMA, "schedule": dict(DEFAULT_SCHEDULE), "created_at": iso(), "updated_at": iso(),
            "schedule_status": {"state": "paused", "active": False, "message": "Automatic generation is off."}}}, upsert=True)


@app.on_event("shutdown")
async def shutdown():
    app.state.index_task.cancel()
    with suppress(asyncio.CancelledError):
        await app.state.index_task
    client.close()
