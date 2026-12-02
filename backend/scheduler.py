"""Built-in automatic generation: a platform cron ticks every 15 minutes and runs any due DMA slots."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

try:
    from backend.core import SYSTEM_ACTOR, db, iso, log, now_utc, parse_iso
    from backend.generation import create_job, execute_job
except ModuleNotFoundError:
    from core import SYSTEM_ACTOR, db, iso, log, now_utc, parse_iso
    from generation import create_job, execute_job

TZ_NAMES = {"America/New_York": "Eastern", "America/Detroit": "Eastern", "America/Indiana/Indianapolis": "Eastern",
            "America/Kentucky/Louisville": "Eastern", "America/Chicago": "Central", "America/Denver": "Mountain",
            "America/Boise": "Mountain", "America/Phoenix": "Arizona", "America/Los_Angeles": "Pacific",
            "America/Anchorage": "Alaska", "America/Juneau": "Alaska", "Pacific/Honolulu": "Hawaii"}
TICK_WINDOW = timedelta(minutes=15)


def tz_label(tz: str) -> str:
    return TZ_NAMES.get(tz) or tz.split("/")[-1].replace("_", " ")


def slot_for_run(run_time: datetime, tz: str, lead_minutes: int) -> datetime:
    """Broadcast slot (top of hour, DMA local time) that a run at run_time prepares."""
    local = (run_time + timedelta(minutes=lead_minutes)).astimezone(ZoneInfo(tz))
    base = local.replace(minute=0, second=0, microsecond=0)
    return base + timedelta(hours=1) if local.minute >= 30 else base


def _runs(dma: dict, start: datetime, hours: int) -> list[tuple[datetime, datetime]]:
    sch = dma.get("schedule") or {}
    tz = ZoneInfo(dma["timezone"])
    local = start.astimezone(tz).replace(minute=0, second=0, microsecond=0)
    out = []
    for i in range(-1, hours):
        slot = local + timedelta(hours=i)
        slot = datetime(slot.year, slot.month, slot.day, slot.hour, tzinfo=tz)
        if slot.weekday() in sch.get("days", list(range(7))) and slot.hour in sch.get("hours", []):
            out.append((slot, (slot.astimezone(timezone.utc) - timedelta(minutes=int(sch.get("lead_minutes", 15)))).astimezone(tz)))
    return out


def upcoming_runs(dma: dict, count: int = 6) -> list[dict]:
    now, tz = now_utc(), ZoneInfo(dma["timezone"])
    out = [{"slot": iso(s), "slot_local": s.isoformat(), "run_at": iso(r), "run_local": r.astimezone(tz).isoformat()}
           for s, r in _runs(dma, now, 24 * 8) if r > now]
    return out[:count]


def next_update_text(dma: dict) -> str:
    sch = dma.get("schedule") or {}
    if not sch.get("enabled"):
        return "Automatic updates are off."
    nxt = upcoming_runs(dma, 1)
    if not nxt:
        return "No broadcast times selected."
    run = parse_iso(nxt[0]["run_at"]).astimezone(ZoneInfo(dma["timezone"]))
    day = "" if run.date() == now_utc().astimezone(ZoneInfo(dma["timezone"])).date() else f"{run.strftime('%A')} "
    return f"Next update: {day}{run.strftime('%I:%M %p').lstrip('0')} {tz_label(dma['timezone'])}"


async def sync_schedule(dma: dict) -> dict:
    enabled = bool((dma.get("schedule") or {}).get("enabled"))
    return {"state": "active" if enabled else "paused", "active": enabled, "synced_at": iso(),
            "message": next_update_text(dma)}


async def delete_schedule(dma_id: str) -> None:
    return None


async def run_due(now: datetime | None = None) -> list[dict]:
    """Run every enabled DMA slot whose preparation time falls in the last tick window."""
    now = now or now_utc()
    results = []
    async for dma in db.dmas.find({"schedule.enabled": True}, {"_id": 0}):
        for slot, run in _runs(dma, now, 3):
            if now - TICK_WINDOW < run <= now + timedelta(minutes=2):
                try:
                    res = await run_scheduled(dma["id"], iso(run), int(dma["schedule"].get("lead_minutes", 15)))
                except Exception as exc:
                    log.exception("scheduled run failed for %s", dma["id"])
                    res = {"status": "failed", "errors": [type(exc).__name__]}
                results.append({"dma_id": dma["id"], "slot": iso(slot), **res})
    return results


async def run_scheduled(dma_id: str, scheduled_time: str | None, lead_minutes: int | None = None,
                        actor: dict | None = None, force: bool = False) -> dict:
    """Compute the slot, load the latest DMA settings and generate all enabled languages."""
    dma = await db.dmas.find_one({"id": dma_id}, {"_id": 0})
    if not dma:
        return {"status": "skipped", "reason": f"DMA {dma_id} not found"}
    sch = dma.get("schedule") or {}
    if not force and not sch.get("enabled"):
        return {"status": "skipped", "reason": "automatic generation is paused for this DMA"}
    lead = int(lead_minutes or sch.get("lead_minutes", 15))
    run_time = parse_iso(scheduled_time) or now_utc()
    slot = slot_for_run(run_time, dma["timezone"], lead)
    if not force and (slot.weekday() not in sch.get("days", list(range(7))) or slot.hour not in sch.get("hours", [])):
        return {"status": "skipped", "reason": f"slot {slot.isoformat()} is outside configured broadcast days/hours"}
    job, created = await create_job(dma=dma, languages=dma.get("languages", ["en"]), area_ids=None,
                                    duration=int(dma.get("default_duration") or sch.get("duration", 60)), trigger="scheduled", slot=slot,
                                    actor=actor or SYSTEM_ACTOR)
    if not created and job["status"] in ("succeeded", "skipped"):
        return {"status": "duplicate", "job_id": job["id"]}
    if not created and job["status"] in ("queued", "running") and \
            now_utc() - (parse_iso(job.get("started_at") or job["created_at"]) or now_utc()) < timedelta(minutes=10):
        return {"status": "in_progress", "job_id": job["id"]}
    result = await execute_job(job["id"])
    return {"status": result["status"], "job_id": job["id"], "errors": result.get("errors", [])}
