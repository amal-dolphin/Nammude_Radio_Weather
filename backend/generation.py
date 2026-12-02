"""The single generation service used by both manual "Generate Now" and the scheduled AWS worker."""
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from pymongo.errors import DuplicateKeyError

try:
    from backend.core import audit, db, iso, log, new_id, now_utc, parse_iso
    from backend.facts import gather_facts
    from backend.fact_ranker import ai_rank
    from backend.script_writer import GenerationError, _words, write_script
except ModuleNotFoundError:
    from core import audit, db, iso, log, new_id, now_utc, parse_iso
    from facts import gather_facts
    from fact_ranker import ai_rank
    from script_writer import GenerationError, _words, write_script

ACTIVE_STATUSES = {"generating", "ready_for_review", "approved", "read"}
STUCK_AFTER = timedelta(minutes=10)


def next_hour_slot(tz: str, ref: datetime | None = None) -> datetime:
    local = (ref or now_utc()).astimezone(ZoneInfo(tz))
    return (local.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1))


def slot_key(dma_id: str, slot: datetime, tz: str) -> str:
    local = slot.astimezone(ZoneInfo(tz))
    return f"{dma_id}:{local.strftime('%Y-%m-%d')}:{local.strftime('%H')}"


def select_areas(dma: dict, area_ids: list[str] | None) -> list[dict]:
    areas = dma.get("coverage_areas", [])
    if area_ids:
        chosen = [a for a in areas if a["id"] in set(area_ids)]
    else:
        chosen = [a for a in areas if a.get("is_default", True)] or areas
    return chosen


def _section_on(kind: str, sections: dict) -> bool:
    part = "traffic" if kind.startswith("traffic") else "weather" if kind.startswith("weather") else "news"
    return sections.get(part, True)


REPEAT_HOURS = 3
REPEAT_KINDS = ("traffic_incident", "traffic_flow", "local_news", "local_event")


def _fact_keys(f: dict) -> set[str]:
    text = re.sub(r"\(reported by.*|\(severity:.*", "", f["text"], flags=re.I)
    if f["kind"].startswith("traffic"):
        text = re.sub(r"\d+(\.\d+)?(\s*(-|to)\s*\d+)?\s*(mph|km/h|minutes?|mins?|%|percent)|\d{1,2}:\d{2}\s*(am|pm)?", "#", text, flags=re.I)
    keys = {f"{f['kind'][:7]}|{re.sub(r'[^a-z0-9#]+', ' ', text.lower()).strip()[:90]}"}
    iid = (f.get("data") or {}).get("incident_id")
    if iid:
        keys.add(f"incident|{iid}")
    return keys


def _same_story(a: set[str], b: set[str]) -> bool:
    common = len(a & b)
    return common >= 2 and common / max(1, min(len(a), len(b))) >= 0.5


async def _drop_repeats(facts: list[dict], dma_id: str, language: str, slot_iso: str) -> tuple[list[dict], int]:
    """Scheduled updates skip traffic/news items already read in this market's recent updates."""
    since = iso(parse_iso(slot_iso) - timedelta(hours=REPEAT_HOURS))
    used, used_news = set(), []
    async for p in db.scripts.find({"dma_id": dma_id, "language": language, "broadcast_time": {"$gt": since, "$lt": slot_iso},
                                    "status": {"$in": ["ready_for_review", "approved", "read"]}}, {"facts": 1, "included_fact_ids": 1}):
        ids = set(p.get("included_fact_ids") or [])
        for f in p.get("facts") or []:
            if f["id"] in ids and f["kind"] in REPEAT_KINDS:
                used |= _fact_keys(f)
                if f["kind"].startswith("local_"):
                    used_news.append(_words(f))

    def repeat(f: dict) -> bool:
        if f["kind"] not in REPEAT_KINDS:
            return False
        if _fact_keys(f) & used:
            return True
        return f["kind"].startswith("local_") and any(_same_story(_words(f), w) for w in used_news)
    keep = [f for f in facts if not repeat(f)]
    if not keep:
        return facts, 0
    return keep, len(facts) - len(keep)


async def create_job(*, dma: dict, languages: list[str], area_ids: list[str] | None, duration: int, trigger: str,
                     slot: datetime, actor: dict, regenerated_from: str | None = None,
                     fixed_facts: dict | None = None, options: dict | None = None) -> tuple[dict, bool]:
    """Create a job doc. Scheduled jobs are idempotent per DMA + local date/hour (returns (job, created))."""
    tz = dma["timezone"]
    key = slot_key(dma["id"], slot, tz)
    options = options or {"incoming_host": (dma.get("incoming_host") or "").strip(),
                          "outgoing_host": (dma.get("outgoing_host") or "").strip(),
                          "attribution": bool(dma.get("news_attribution"))}
    job = {
        "id": new_id("job_"), "type": trigger, "dma_id": dma["id"], "dma_name": dma["name"], "timezone": tz,
        "languages": languages, "coverage_area_ids": area_ids or [], "duration": duration,
        "broadcast_time": iso(slot), "broadcast_local": slot.astimezone(ZoneInfo(tz)).isoformat(),
        "status": "queued", "stage": "queued", "created_at": iso(), "started_at": None, "finished_at": None,
        "requested_by": actor, "script_ids": [], "errors": [], "provider_status": None, "attempts": 0,
        "regenerated_from": regenerated_from, "results": [], "fixed_facts": fixed_facts, "options": options,
    }
    if trigger == "scheduled":
        job["idempotency_key"] = key
        try:
            await db.generation_jobs.insert_one(dict(job))
        except DuplicateKeyError:
            existing = await db.generation_jobs.find_one({"idempotency_key": key}, {"_id": 0})
            return existing, False
    else:
        await db.generation_jobs.insert_one(dict(job))
    return job, True


async def _stage(job_id: str, stage: str, **extra) -> None:
    await db.generation_jobs.update_one({"id": job_id}, {"$set": {"stage": stage, **extra}})


async def _claim_script(job: dict, dma: dict, language: str, areas: list[dict]) -> dict | None:
    """Create the per-language script record, or (scheduled) reuse a failed/stuck one with the same idempotency key."""
    tz = dma["timezone"]
    doc = {
        "id": new_id("scr_"), "job_id": job["id"], "trigger": job["type"], "dma_id": dma["id"], "dma_name": dma["name"],
        "station_name": dma.get("station_name"), "options": job.get("options") or {}, "coverage_area_ids": [a["id"] for a in areas],
        "coverage_area_names": [a["name"] for a in areas], "language": language, "duration": job["duration"],
        "broadcast_time": job["broadcast_time"], "broadcast_local": job["broadcast_local"], "timezone": tz,
        "status": "generating", "created_at": iso(), "generated_at": None, "headline": None,
        "original_text": None, "edited_text": None, "estimated_seconds": None, "facts": [], "included_fact_ids": [],
        "source_timestamps": [], "producer_notes": [], "provider_status": None, "error": None,
        "generated_by": job["requested_by"], "edited_by": None, "edited_at": None, "approved_by": None,
        "approved_at": None, "read_by": None, "read_at": None, "audio": None,
        "regenerated_from": job.get("regenerated_from"), "units": dma.get("units", "imperial"),
    }
    if job["type"] != "scheduled":
        await db.scripts.insert_one(dict(doc))
        return doc
    doc["idempotency_key"] = f"{job['idempotency_key']}:{language}"
    try:
        await db.scripts.insert_one(dict(doc))
        return doc
    except DuplicateKeyError:
        existing = await db.scripts.find_one({"idempotency_key": doc["idempotency_key"]}, {"_id": 0})
        stuck = existing["status"] == "generating" and (now_utc() - (parse_iso(existing["created_at"]) or now_utc())) > STUCK_AFTER
        if existing["status"] in ACTIVE_STATUSES and not stuck:
            return None
        await db.scripts.update_one({"id": existing["id"]}, {"$set": {"status": "generating", "error": None, "job_id": job["id"], "options": job.get("options") or {}}})
        return {**existing, "status": "generating", "job_id": job["id"]}


async def execute_job(job_id: str) -> dict:
    job = await db.generation_jobs.find_one({"id": job_id}, {"_id": 0})
    await db.generation_jobs.update_one({"id": job_id}, {"$set": {"status": "running", "started_at": iso(), "stage": "loading_settings"},
                                                         "$inc": {"attempts": 1}})
    dma = await db.dmas.find_one({"id": job["dma_id"]}, {"_id": 0})
    if not dma:
        return await _finish(job_id, "failed", [f"DMA '{job['dma_id']}' no longer exists."])
    areas = select_areas(dma, job["coverage_area_ids"])
    if not areas:
        return await _finish(job_id, "failed", ["No coverage areas are configured for this DMA."])

    claimed = []
    for lang in job["languages"]:
        s = await _claim_script(job, dma, lang, areas)
        if s:
            claimed.append(s)
    if not claimed:
        return await _finish(job_id, "skipped", [], note="Scripts for this slot already exist (idempotent retry).")
    await db.generation_jobs.update_one({"id": job_id}, {"$addToSet": {"script_ids": {"$each": [s["id"] for s in claimed]}}})

    await _stage(job_id, "fetching_data")
    fixed = job.get("fixed_facts")
    if fixed:
        gathered = {"facts": fixed["facts"], "provider_status": fixed["provider_status"],
                    "notes": [f"Rewritten from {len(fixed['required'])} producer-selected fact(s) retrieved earlier; data was not re-fetched."]}
    else:
        try:
            gathered = await gather_facts(areas, dma.get("units", "imperial"), dma)
        except Exception as exc:  # unexpected provider adapter failure must still be visible
            log.exception("fact gathering failed")
            gathered = {"facts": [], "notes": [f"Provider adapters failed: {type(exc).__name__}"], "provider_status": None}
    slot_local = parse_iso(job["broadcast_time"]).astimezone(ZoneInfo(dma["timezone"]))
    sections = (job.get("options") or {}).get("sections")
    if sections and not fixed:
        gathered["facts"] = [f for f in gathered["facts"] if _section_on(f["kind"], sections)]
    if not fixed and gathered["facts"]:
        await _stage(job_id, "ranking_facts")
        gathered["facts"], rank_note = await ai_rank(gathered["facts"], dma=dma,
                                                     slot_local=slot_local.strftime("%A %B %d, %Y %I:%M %p %Z"))
        if rank_note:
            gathered["notes"].append(rank_note)
    facts, notes, pstatus = gathered["facts"], gathered["notes"], gathered["provider_status"]
    await _stage(job_id, "writing_script", provider_status=pstatus, fact_count=len(facts))

    errors = []
    for s in claimed:
        update = {"facts": facts, "provider_status": pstatus}
        use, s_notes = facts, notes
        if job.get("type") == "scheduled" and not fixed and facts:
            use, skipped = await _drop_repeats(facts, dma["id"], s["language"], job["broadcast_time"])
            if skipped:
                s_notes = notes + [f"Skipped {skipped} traffic/news item(s) already used in this market's updates in the last {REPEAT_HOURS} hours."]
        if not facts:
            update |= {"status": "failed", "error": "No usable traffic or weather data was returned. No script was generated.",
                       "producer_notes": notes}
        else:
            try:
                out = await write_script(dma=dma, areas=areas, language=s["language"], duration=job["duration"],
                                         slot_local=slot_local.strftime("%A %B %d, %Y %I:%M %p %Z"),
                                         timezone_name=dma["timezone"], provider_notes=s_notes,
                                         facts=[f for f in facts if f["id"] in fixed["required"]] if fixed else use,
                                         must_include=fixed["required"] if fixed else None,
                                         options=job.get("options") or {})
                update |= {"status": "ready_for_review", "generated_at": iso(), "headline": out["headline"],
                           "original_text": out["script"], "estimated_seconds": out["estimated_seconds"],
                           "included_fact_ids": out["included_fact_ids"], "source_timestamps": out["source_timestamps"],
                           "producer_notes": list(dict.fromkeys(s_notes + out["producer_notes"])), "model": out["model"], "error": None}
            except GenerationError as exc:
                update |= {"status": "failed", "error": str(exc), "producer_notes": notes}
        if update["status"] == "failed":
            errors.append(f"[{s['language']}] {update['error']}")
        await db.scripts.update_one({"id": s["id"]}, {"$set": update})
        if update["status"] == "ready_for_review":
            await _auto_audio(s["id"], dma, s["language"], job)
        await audit(job["requested_by"], "script.generated" if update["status"] != "failed" else "script.generation_failed",
                    "script", s["id"], {"job_id": job_id, "language": s["language"], "trigger": job["type"],
                                        "error": update.get("error")})
    if job.get("regenerated_from") and len(errors) < len(claimed):
        await db.scripts.update_one({"id": job["regenerated_from"], "status": {"$in": ["ready_for_review", "failed"]}},
                                    {"$set": {"status": "superseded"}})
    status = "succeeded" if not errors else ("failed" if len(errors) == len(claimed) else "partial")
    await _stage(job_id, "done")
    return await _finish(job_id, status, errors)


async def _auto_audio(script_id: str, dma: dict, language: str, job: dict) -> None:
    """Every new script gets its MP3 right away, in the chosen (or market default) voice."""
    import asyncio
    try:
        import backend.audio as audio_svc
    except ModuleNotFoundError:
        import audio as audio_svc
    if not audio_svc.audio_enabled():
        return
    reader = (job.get("options") or {}).get("voice") or (dma.get("default_voices") or {}).get(language) or "female"
    await db.scripts.update_one({"id": script_id}, {"$set": {"audio": {"status": "generating", "requested_at": iso(), "auto": True,
                                                                       "requested_by": job["requested_by"], "reader": reader, "format": "solo"}}})
    asyncio.create_task(audio_svc.generate_audio(script_id, job["requested_by"], reader, "solo"))


async def _finish(job_id: str, status: str, errors: list[str], note: str | None = None) -> dict:
    await db.generation_jobs.update_one({"id": job_id}, {"$set": {"status": status, "finished_at": iso(), "errors": errors,
                                                                  "note": note, "stage": "done"}})
    return await db.generation_jobs.find_one({"id": job_id}, {"_id": 0})


async def run_job_safely(job_id: str) -> None:
    try:
        await execute_job(job_id)
    except Exception as exc:
        log.exception("generation job %s crashed", job_id)
        await _finish(job_id, "failed", [f"Internal error: {type(exc).__name__}"])
        await db.scripts.update_many({"job_id": job_id, "status": "generating"},
                                     {"$set": {"status": "failed", "error": f"Internal error: {type(exc).__name__}"}})
