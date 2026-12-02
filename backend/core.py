import logging
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient

load_dotenv(Path(__file__).parent / ".env")

client = AsyncIOMotorClient(os.environ["MONGO_URL"])
db = client[os.environ["DB_NAME"]]
log = logging.getLogger("airdesk")

SYSTEM_ACTOR = {"user_id": "system:aws-worker", "email": None, "name": "Automatic scheduler"}


def env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime | None = None) -> str:
    return (dt or now_utc()).astimezone(timezone.utc).isoformat()


def parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def new_id(prefix: str = "") -> str:
    return f"{prefix}{uuid.uuid4().hex[:20]}"


def actor_of(member: dict) -> dict:
    return {"user_id": member["user_id"], "email": member.get("email"), "name": member.get("name")}


async def audit(actor: dict, action: str, entity_type: str, entity_id: str, details: dict | None = None) -> None:
    await db.audit_logs.insert_one({
        "id": new_id("aud_"),
        "ts": iso(),
        "actor": actor,
        "action": action,
        "entity_type": entity_type,
        "entity_id": entity_id,
        "details": details or {},
    })
