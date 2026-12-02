import os

import requests
from fastapi import Depends, HTTPException
from pymongo import ReturnDocument
from starlette.concurrency import run_in_threadpool

try:
    from backend.clerk_auth import require_user
    from backend.core import db, iso
except ModuleNotFoundError:
    from clerk_auth import require_user
    from core import db, iso

# Highest first. "pending" = signed in but not invited/approved: no access to anything.
ROLES = ["admin", "producer", "pending"]
DEFAULT_ROLE = "pending"
RETIRED_ROLES: dict[str, str] = {}
RANK = {r: len(ROLES) - i for i, r in enumerate(ROLES)}
ROLE_LABELS = {"admin": "Admin", "producer": "Producer / RJ", "pending": "No access"}

ENV = "live" if os.environ.get("CLERK_PUBLISHABLE_KEY", "").startswith("pk_live_") else "preview"
IN_ENV = {"env": {"$in": [ENV, None]}}


def effective_role(role) -> str:
    role = RETIRED_ROLES.get(role, role)
    return role if role in ROLES else DEFAULT_ROLE


def _clerk_profile(user_id: str) -> dict:
    r = requests.get(f"https://api.clerk.com/v1/users/{user_id}", timeout=10,
                     headers={"Authorization": f"Bearer {os.environ['CLERK_SECRET_KEY']}", "User-Agent": "airdesk"})
    r.raise_for_status()
    data = r.json()
    verified = [e["email_address"].lower() for e in data.get("email_addresses", [])
                if (e.get("verification") or {}).get("status") == "verified"]
    name = " ".join(x for x in [data.get("first_name"), data.get("last_name")] if x) or None
    return {"emails": verified, "name": name}


def _admin_emails() -> set[str]:
    return {e.strip().lower() for e in os.environ.get("ADMIN_EMAIL", "").split(",") if e.strip()}


async def _accept_invite(emails: list[str]) -> str | None:
    if not emails:
        return None
    inv = await db.invites.find_one_and_update(
        {"email": {"$in": emails}, "status": "pending", **IN_ENV},
        {"$set": {"status": "accepted", "accepted_at": iso()}},
    )
    return effective_role(inv["role"]) if inv else None


async def current_member(user: dict = Depends(require_user)) -> dict:
    uid = user["user_id"]
    member = await db.users.find_one({"user_id": uid}, {"_id": 0})
    if member is None or not member.get("role"):
        profile = await run_in_threadpool(_clerk_profile, uid)
        emails = profile["emails"]
        if any(e in _admin_emails() for e in emails):
            role = "admin"
        else:
            role = await _accept_invite(emails) or DEFAULT_ROLE
        fields = {"email": emails[0] if emails else None, "name": profile["name"]}
        await db.users.update_one({"user_id": uid, "role": {"$in": [None, ""]}}, {"$set": {"role": role, **fields}})
        member = await db.users.find_one_and_update(
            {"user_id": uid},
            {"$setOnInsert": {"user_id": uid, "role": role, "created_at": iso(), **fields}},
            upsert=True, projection={"_id": 0}, return_document=ReturnDocument.AFTER)
    elif effective_role(member.get("role")) == DEFAULT_ROLE and member.get("email") and not member.get("removed"):
        role = await _accept_invite([member["email"]])
        if role:
            await db.users.update_one({"user_id": uid}, {"$set": {"role": role}})
            member["role"] = role
    if member.get("env") != ENV:
        await db.users.update_one({"user_id": uid}, {"$set": {"env": ENV}})
    return {**member, "env": ENV, "role": effective_role(member["role"])}


def require_role(*roles: str):
    async def check(member: dict = Depends(current_member)) -> dict:
        if member["role"] not in roles:
            raise HTTPException(status_code=403, detail="Not allowed")
        return member
    return check


require_staff = require_role("admin", "producer")
require_admin = require_role("admin")
