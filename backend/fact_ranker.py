import json

import openai
from pydantic import BaseModel, Field, ValidationError

try:
    from backend.core import env, log
except ModuleNotFoundError:
    from core import env, log

RANK_RULES = """You are the news editor for a local radio traffic, weather & news update. Rank EVERY fact for on-air importance to listeners in this DMA right now.
Priority tiers:
1 = immediate safety issues, severe weather warnings/watches, road closures on major routes, major incidents (crashes, hazmat, fires, evacuations, boil-water notices).
2 = traffic disruptions with significant delays on important routes; ongoing closures on main roads; weather advisories.
3 = current weather conditions and forecast changes relevant to listeners.
4 = timely, high-impact local news, airport/travel advisories, sports-related traffic, community events.
For local_news / local_event facts, score by importance AND relevance to local listeners' daily lives in this DMA: public safety, travel/airport, roads/transit, schools and public services, weather impacts, major community events and significant local decisions score 50-100; celebrity, sports scores/gossip, business openings, minor crime, opinion, national/international or out-of-area stories score below 40.
Also give score 0-100 (higher = more important) to order facts within and across tiers.
Lower the score (and note it in reason) for facts that are stale, vague (no road or place named), outside the DMA, national, or of little listener value. Old long-running construction is less urgent than a fresh incident.
Consider broadcast_local_time when judging freshness. Never change facts; only rank them.
reason: max 12 words, in English, for the producer.
Return every input fact id exactly once."""

SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["ranking"],
    "properties": {"ranking": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": ["id", "priority", "score", "reason"],
        "properties": {"id": {"type": "string"}, "priority": {"type": "integer", "enum": [1, 2, 3, 4]},
                       "score": {"type": "integer"}, "reason": {"type": "string"}}}}},
}


class Ranked(BaseModel):
    id: str
    priority: int = Field(ge=1, le=4)
    score: int
    reason: str


class RankOut(BaseModel):
    ranking: list[Ranked]


async def ai_rank(facts: list[dict], *, dma: dict, slot_local: str) -> tuple[list[dict], str | None]:
    """Re-rank facts with OpenAI. Returns (facts, note); on failure keeps the rule-based order and explains why."""
    if not facts:
        return facts, None
    payload = {"dma": dma.get("name"), "broadcast_local_time": slot_local,
               "coverage_areas": [a["name"] for a in dma.get("coverage_areas", [])],
               "facts": [{"id": f["id"], "kind": f["kind"], "area": f["area"], "fact": f["text"],
                          "source_time": f.get("source_time") or ""} for f in facts]}
    client = openai.AsyncOpenAI(api_key=env("OPENAI_API_KEY"), timeout=60, max_retries=1)
    try:
        r = await client.responses.create(
            model=env("OPENAI_MODEL"),
            input=[{"role": "developer", "content": RANK_RULES},
                   {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}],
            max_output_tokens=6000,
            text={"format": {"type": "json_schema", "name": "fact_ranking", "strict": True, "schema": SCHEMA}})
        out = RankOut.model_validate(json.loads(r.output_text))
    except (openai.OpenAIError, json.JSONDecodeError, ValidationError, TypeError) as exc:
        log.warning("AI ranking failed: %s", type(exc).__name__)
        return facts, f"AI ranking unavailable ({type(exc).__name__}); built-in priority rules were used."
    finally:
        await client.close()

    by_id = {x.id: x for x in out.ranking}
    for f in facts:
        x = by_id.get(f["id"])
        if x:
            f.update(priority=x.priority, rank_score=max(0, min(100, x.score)), rank_reason=x.reason.strip()[:120], ranked_by="ai")
        else:
            f.update(rank_score=-1, ranked_by="rules")
    ordered = sorted(facts, key=lambda f: (f["priority"], -f.get("rank_score", -1)))
    for n, f in enumerate(ordered, 1):
        f["rank"] = n
    return ordered, None
