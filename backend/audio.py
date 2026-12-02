"""Optional ElevenLabs audio preview. Disabled unless ELEVENLABS_ENABLED=true and ELEVENLABS_API_KEY is set."""
import hashlib
import hmac
import re
import secrets
import time
import uuid
from urllib.parse import quote

try:
    from backend.tts_normalize import apply_pronunciations, normalize, warnings as tts_warnings  # noqa: F401
except ModuleNotFoundError:
    from tts_normalize import apply_pronunciations, normalize, warnings as tts_warnings  # noqa: F401

from bson import ObjectId
from motor.motor_asyncio import AsyncIOMotorGridFSBucket
from starlette.concurrency import run_in_threadpool

try:
    from backend.core import audit, db, env, iso, log
except ModuleNotFoundError:
    from core import audit, db, env, iso, log

URL_TTL_SECONDS = 600


def audio_enabled() -> bool:
    return env("ELEVENLABS_ENABLED").lower() == "true" and bool(env("ELEVENLABS_API_KEY"))


DEFAULT_VOICES = {"en_male": "8GmsjNWRZ3Rk8VmRpvBZ", "ml_male": "8GmsjNWRZ3Rk8VmRpvBZ",
                  "en_female": "1FmDfZG0Nx2dCk793S1a", "ml_female": "1FmDfZG0Nx2dCk793S1a"}


def voice_for(dma: dict, language: str, gender: str) -> str:
    key = f"{language}_{gender}"
    return (dma.get("voices") or {}).get(key) or DEFAULT_VOICES.get(key) or env(f"ELEVENLABS_VOICE_ID_{language.upper()}_{gender.upper()}")


async def auto_voice(gender: str) -> str | None:
    voices = await list_voices()
    premade = [v for v in voices if v["category"] == "premade"] or voices
    match = [v for v in premade if v["labels"].get("gender", "").lower() == gender]
    return (match or premade)[0]["voice_id"] if premade else None


def _market(dma: dict, script: dict) -> str:
    name = (dma.get("name") or script.get("dma_name") or "").split(",")[0]
    name = re.sub(r"\s*\(([^)]*)\)", r" \1", name)
    return re.sub(r"\s*[–—/-]\s*", " ", name).strip()


def _topics(script: dict, names: dict) -> str:
    sec = (script.get("options") or {}).get("sections") or {}
    parts = [names[k] for k in ("traffic", "weather", "news") if sec.get(k, True)]
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + names["and"] + parts[-1]


def host_lines(dma: dict, script: dict) -> tuple[str, str]:
    market = _market(dma, script)
    station = (dma.get("station_name") or "").strip()
    station = "" if station.startswith("[") else station
    if script["language"] == "ml":
        by = f"{station} അവതരിപ്പിക്കുന്ന " if station else ""
        topics = _topics(script, {"traffic": "ട്രാഫിക്", "weather": "കാലാവസ്ഥ", "news": "local news", "and": ", "})
        return (f"നമസ്കാരം! {by}{market} {topics} അപ്‌ഡേറ്റിലേക്ക് എല്ലാവർക്കും സ്വാഗതം. ഇനി നമ്മുടെ RJ-യിലേക്ക്.",
                f"ഇതായിരുന്നു {market} {topics} അപ്‌ഡേറ്റ്. Thanks for listening.")
    try:
        hour = int((script.get("broadcast_local") or "")[11:13])
    except ValueError:
        hour = 9
    greet = "Good morning" if hour < 12 else "Good afternoon" if hour < 17 else "Good evening"
    on = f" on {station}" if station else ""
    topics = _topics(script, {"traffic": "traffic", "weather": "weather", "news": "local news", "and": " and "})
    return (f"{greet}, and welcome to this hour's {market} {topics} update{on}. Here's our RJ.",
            f"That was your {market} {topics} update. Thanks for listening.")


def _strip_id3(data: bytes) -> bytes:
    if data[:3] == b"ID3" and len(data) >= 10:
        size = (data[6] << 21) | (data[7] << 14) | (data[8] << 7) | data[9]
        data = data[10 + size:]
    return _strip_info_frame(data)


_BITRATES = [0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320]


def _strip_info_frame(data: bytes) -> bytes:
    if len(data) < 4 or data[0] != 0xFF or (data[1] & 0xFE) != 0xFA or not (b"Info" in data[:200] or b"Xing" in data[:200]):
        return data
    idx, rate_idx, pad = data[2] >> 4, (data[2] >> 2) & 3, (data[2] >> 1) & 1
    if not 0 < idx < 15 or rate_idx == 3:
        return data
    return data[144 * _BITRATES[idx] * 1000 // [44100, 48000, 32000][rate_idx] + pad:]


def _voices() -> list[dict]:
    from elevenlabs.client import ElevenLabs
    res = ElevenLabs(api_key=env("ELEVENLABS_API_KEY"), timeout=30).voices.get_all()
    return [{"voice_id": v.voice_id, "name": v.name, "category": v.category,
             "labels": {k: str(val) for k, val in (v.labels or {}).items()}} for v in res.voices]


async def list_voices() -> list[dict]:
    return await run_in_threadpool(_voices)


SAMPLE_TEXT = {
    "en": "Thanks for tuning in. Traffic is moving well on the main highways this morning. Right now it's 54 degrees and sunny.",
    "ml": "Thanks for tuning in. ഇന്ന് രാവിലെ main highways-ൽ traffic നന്നായി നീങ്ങുന്നുണ്ട്. ഇപ്പോൾ temperature 54 degrees, നല്ല sunny weather ആണ്.",
}


async def voice_sample(language: str, gender: str) -> bytes:
    """Short cached demo clip for the voice a market would use."""
    voice = voice_for({}, language, gender)
    key = f"{language}:{voice}"
    hit = await db.voice_samples.find_one({"key": key})
    if hit:
        return bytes(hit["mp3"])
    model = env(f"ELEVENLABS_MODEL_{language.upper()}")
    mp3 = await run_in_threadpool(_tts, SAMPLE_TEXT[language], voice, model, None, None, "friendly")
    await db.voice_samples.update_one({"key": key}, {"$set": {"key": key, "mp3": mp3, "created_at": iso()}}, upsert=True)
    return mp3


TONE_SETTINGS = {
    "alert": {"stability": 0.5, "style": 0.22, "speed": 1.0},
    "friendly": {"stability": 0.48, "style": 0.28, "speed": 1.0},
    "lively": {"stability": 0.42, "style": 0.38, "speed": 1.02},
    "calm": {"stability": 0.65, "style": 0.05, "speed": 0.96},
    "concerned": {"stability": 0.58, "style": 0.12, "speed": 0.98},
    "reassuring": {"stability": 0.55, "style": 0.18, "speed": 0.99},
    "opening": {"stability": 0.6, "style": 0.15, "speed": 0.93},
}
VOICE_SEED = 4207
EXCITED = r"\b(festival|parade|celebrat\w*|holiday lights|concert|fair|wins|won(?!['’]t)|championship|reopens|grand opening)\b"
NOT_POSITIVE = r"\b(closed|closure|cancel\w*|won['’]t|not|no longer|delay\w*|postponed)\b"
REASSURE = r"\b(moving (normally|smoothly|well)|reopened|has cleared|cleared|no (major )?delays|back to normal)\b|സാധാരണ നിലയിൽ"
TRAGIC = r"\b(died|dies|dead|death|deaths|killed|fatal|fatally|shooting|shot|stabbing|injured|injuries|injury|victim|victims|murder|homicide|drowned|missing child)\b|മരിച്ച|മരണ|പരിക്ക|കൊല"
SEVERE = r"\b(warnings?|watch(es)?|advisor(y|ies)|tornado(es)?|floods?|flooding|hurricanes?|severe|hazardous|ice storms?|blizzards?)\b"
GUIDANCE = r"\b(officials recommend|recommend|advised|advise|urged|urge|plan ahead|allow extra|arrive at least|arriving at least)\b"
POSITIVE = r"\b(festival|parade|celebrat\w*|holiday|lights|concert|fair|kicks off|opening|returns|win|wins|won|family|fun|market|show|game)\b"


def sentence_tone(sentence: str, section: str) -> str:
    s = sentence.lower()
    if re.search(TRAGIC, s):
        return "calm"
    if re.search(SEVERE, s):
        return "concerned"
    if re.search(GUIDANCE, s):
        return "reassuring"
    if section == "traffic":
        return "alert"
    if section == "news" and re.search(POSITIVE, s) and not re.search(NOT_POSITIVE, s):
        return "lively"
    return "friendly"


def _section(sentence: str, current: str) -> str:
    s = sentence.lower()
    if "first, traffic" in s or re.search(r"ആദ്യം\s*traffic", s):
        return "traffic"
    if "your weather" in s or re.search(r"weather\s*(നോക്കാം|ലേക്ക്)", s) or s.startswith("ഇനി weather"):
        return "weather"
    if "in the news" in s or re.search(r"ഇനി\s*news", s):
        return "news"
    return current


def _voice_settings(model_id: str, tone: str = "friendly"):
    from elevenlabs import VoiceSettings
    if model_id.startswith("eleven_v3"):
        return VoiceSettings(stability=0.5, similarity_boost=0.75, use_speaker_boost=True)
    t = TONE_SETTINGS.get(tone, TONE_SETTINGS["friendly"])
    return VoiceSettings(stability=t["stability"], similarity_boost=0.8, style=t["style"], use_speaker_boost=True, speed=t["speed"])


def _tts(text: str, voice_id: str, model_id: str, previous_text: str | None = None, next_text: str | None = None,
         tone: str = "friendly") -> bytes:
    from elevenlabs.client import ElevenLabs
    client = ElevenLabs(api_key=env("ELEVENLABS_API_KEY"), timeout=90)
    stitch = {} if model_id.startswith("eleven_v3") else {"previous_text": previous_text, "next_text": next_text}
    return b"".join(client.text_to_speech.convert(text=text, voice_id=voice_id, model_id=model_id,
                                                   voice_settings=_voice_settings(model_id, tone), seed=VOICE_SEED,
                                                   output_format="mp3_44100_128", **stitch))


def audio_tag(text: str, tone: str, first: bool, new_topic: bool) -> str | None:
    """At most one ElevenLabs v3 tag per chunk, only where it fits."""
    s = text.lower()
    if first:
        return "[slowly]"
    if re.search(EXCITED, s) and tone == "lively" and not re.search(NOT_POSITIVE, s):
        return "[excited]"
    if re.search(REASSURE, s) and tone not in ("calm", "concerned"):
        return "[softly]"
    return "[pause]" if new_topic else None


SAMPLE_RATE = 44100
CHUNK_CHARS = 450
TARGET_DBFS = -20.0


TONE_PRIORITY = ["calm", "concerned", "reassuring", "alert", "lively", "friendly"]


def _stronger(a: str | None, b: str) -> str:
    return b if a is None else min(a, b, key=TONE_PRIORITY.index)


def chunk_text(spoken: str) -> list[tuple[str, float, str]]:
    """Chunks of same-tone sentences (one request each); returns (text, pause seconds after, tone)."""
    out, section = [], "intro"
    paras = [p.strip() for p in re.split(r"\n\s*\n", spoken) if p.strip()]
    for p in paras:
        cur, cur_tone, para = "", None, []
        for s in re.split(r"(?<!\b[A-Z]\.)(?<=[.!?।])\s+(?![a-z\u0D00-\u0D7F])", p):
            section = _section(s, section)
            tone = sentence_tone(s, section)
            if cur and (tone != cur_tone and len(cur) >= 40 or len(cur) + len(s) + 1 > CHUNK_CHARS):
                para.append([cur, 0.35 if tone != cur_tone else 0.3, cur_tone])
                cur, cur_tone = s, tone
            else:
                cur = f"{cur} {s}".strip()
                cur_tone = _stronger(cur_tone, tone) if len(cur) > len(s) else tone
        if cur:
            if para and len(cur) < 40:
                para[-1][0] = f"{para[-1][0]} {cur}"
            else:
                para.append([cur, 0.8, cur_tone])
        if para:
            para[-1][1] = 0.8
        out += [tuple(c) for c in para]
    return out


def _decode(mp3: bytes):
    import miniaudio
    return miniaudio.decode(mp3, output_format=miniaudio.SampleFormat.SIGNED16, nchannels=1, sample_rate=SAMPLE_RATE).samples


def _level(samples):
    """Slow automatic gain: keeps voiced phrases near the target loudness across the whole chunk, without clipping."""
    import array
    import math
    frame, n = 2205, len(samples)
    target = 32768 * 10 ** (TARGET_DBFS / 20)
    rms, peaks = [], []
    for i in range(0, n, frame):
        w = samples[i:i + frame]
        voiced = [x for x in w if abs(x) > 120]
        rms.append(math.sqrt(sum(x * x for x in voiced) / len(voiced)) if len(voiced) > frame // 10 else None)
        peaks.append(max((abs(x) for x in w), default=0))
    gains, g = [], None
    for k in range(len(rms)):
        near = [r for r in rms[max(0, k - 6):k + 7] if r]
        want = min(max(target / (sum(near) / len(near)), 0.5), 10.0) if near else (g or 1.0)
        g = want if g is None else g * 0.8 + want * 0.2
        gains.append(g)
    ceiling = 29000
    out = array.array("h", bytes(2 * n))
    for k, gk in enumerate(gains):
        nxt = gains[k + 1] if k + 1 < len(gains) else gk
        start = k * frame
        cap = ceiling / peaks[k] if peaks[k] else 10.0
        for j in range(min(frame, n - start)):
            v = samples[start + j] * min(gk + (nxt - gk) * j / frame, cap)
            out[start + j] = max(-32767, min(32767, int(v)))
    return out


def _encode(samples) -> bytes:
    import lameenc
    enc = lameenc.Encoder()
    enc.set_bit_rate(128)
    enc.set_in_sample_rate(SAMPLE_RATE)
    enc.set_channels(1)
    enc.set_quality(2)
    return bytes(enc.encode(samples.tobytes()) + enc.flush())


def render(segments: list[dict], voices_by_role: dict, model: str) -> bytes:
    import array
    pcm = array.array("h")
    v3 = model.startswith("eleven_v3")
    first, last_pause = True, 0.0
    for seg in segments:
        chunks = chunk_text(seg["spoken"])
        for i, (text, pause, tone) in enumerate(chunks):
            prev = chunks[i - 1][0] if i else None
            nxt = chunks[i + 1][0] if i + 1 < len(chunks) else None
            tag = audio_tag(text, tone, first, last_pause >= 0.8) if v3 else None
            say = f"{tag} {text}" if tag else text
            mp3 = _tts(say, voices_by_role[seg["role"]], model, prev, nxt, "opening" if first and not v3 else tone)
            first, last_pause = False, pause
            if not mp3:
                raise ValueError("ElevenLabs returned empty audio.")
            pcm.extend(_level(_decode(mp3)))
            pcm.extend(array.array("h", bytes(int(SAMPLE_RATE * pause) * 2)))
    return _encode(pcm)


def _s3():
    import boto3
    return boto3.client("s3", region_name=env("AWS_REGION"))


async def _store(script_id: str, data: bytes) -> dict:
    if env("AUDIO_S3_BUCKET"):
        key = f"audio/{script_id}/{uuid.uuid4().hex}.mp3"
        await run_in_threadpool(lambda: _s3().put_object(Bucket=env("AUDIO_S3_BUCKET"), Key=key, Body=data,
                                                         ContentType="audio/mpeg", ServerSideEncryption="AES256"))
        return {"storage": "s3", "key": key}
    bucket = AsyncIOMotorGridFSBucket(db, bucket_name="audio")
    file_id = await bucket.upload_from_stream(f"{script_id}.mp3", data, metadata={"script_id": script_id})
    async for old in db["audio.files"].find({"metadata.script_id": script_id, "_id": {"$ne": file_id}}, {"_id": 1}):
        await bucket.delete(old["_id"])
    return {"storage": "gridfs", "key": str(file_id)}


_signing = {"key": ""}


async def init_signing_key() -> None:
    if env("AUDIO_URL_SECRET"):
        _signing["key"] = env("AUDIO_URL_SECRET")
        return
    await db.settings.update_one({"id": "audio_signing"}, {"$setOnInsert": {"secret": secrets.token_hex(32)}}, upsert=True)
    _signing["key"] = (await db.settings.find_one({"id": "audio_signing"}))["secret"]


def _sign(key: str, exp: int) -> str:
    return hmac.new(_signing["key"].encode(), f"{key}:{exp}".encode(), hashlib.sha256).hexdigest()


async def signed_url(audio: dict, api_base: str, filename: str | None = None) -> str:
    if audio["storage"] == "s3":
        params = {"Bucket": env("AUDIO_S3_BUCKET"), "Key": audio["key"]}
        if filename:
            params["ResponseContentDisposition"] = f'attachment; filename="{filename}"'
        return await run_in_threadpool(lambda: _s3().generate_presigned_url(
            "get_object", Params=params, ExpiresIn=URL_TTL_SECONDS))
    exp = int(time.time()) + URL_TTL_SECONDS
    url = f"{api_base}/api/audio/stream?f={audio['key']}&exp={exp}&sig={_sign(audio['key'], exp)}"
    return f"{url}&dl={quote(filename)}" if filename else url


def verify_signature(key: str, exp: int, sig: str) -> bool:
    return exp > time.time() and bool(_signing["key"]) and hmac.compare_digest(_sign(key, exp), sig)


async def open_gridfs(key: str):
    bucket = AsyncIOMotorGridFSBucket(db, bucket_name="audio")
    return await bucket.open_download_stream(ObjectId(key))


def audio_segments(script: dict, dma: dict, fmt: str) -> list[dict]:
    """Original text and its pronunciation-ready version for each spoken segment."""
    text = script.get("edited_text") or script.get("original_text") or ""
    raw = [("rj", text)]
    if fmt == "duo":
        intro, outro = host_lines(dma, script)
        raw = [("host", intro), ("rj", text), ("host", outro)]
    out = []
    for role, t in raw:
        spoken = normalize(t.strip(), dma.get("pronunciations") or [])
        out.append({"role": role, "text": t.strip(), "spoken": spoken, "warnings": tts_warnings(spoken)})
    return out


def mp3_seconds(data: bytes) -> float:
    return round(len(data) * 8 / 128000, 1)


async def generate_audio(script_id: str, actor: dict, reader: str = "male", fmt: str = "duo") -> None:
    script = await db.scripts.find_one({"id": script_id}, {"_id": 0})
    dma = await db.dmas.find_one({"id": script["dma_id"]}, {"_id": 0}) or {}
    lang = script["language"]
    model = env(f"ELEVENLABS_MODEL_{lang.upper()}")
    host = "female" if reader == "male" else "male"
    text = script.get("edited_text") or script.get("original_text") or ""
    choice = {"reader": reader, "format": fmt}
    try:
        voice = voice_for(dma, lang, reader) or await auto_voice(reader)
        if not voice or not model:
            raise ValueError(f"No ElevenLabs voice/model configured for language '{lang}'.")
        segments = audio_segments(script, dma, fmt)
        voices_by_role = {"rj": voice}
        if fmt == "duo":
            voices_by_role["host"] = voice_for(dma, lang, host) or await auto_voice(host)
            choice["host_voice_id"] = voices_by_role["host"]
        choice["spoken_text"] = "\n\n".join(s["spoken"] for s in segments)
        choice["warnings"] = list({w["token"]: w for s in segments for w in s["warnings"]}.values())
        data = await run_in_threadpool(render, segments, voices_by_role, model)
        stored = await _store(script_id, data)
        seconds = mp3_seconds(data)
        target = script.get("duration") or 60
        choice["duration_seconds"] = seconds
        if abs(seconds - target) > target * 0.2:
            choice["duration_note"] = (f"Audio runs {seconds:.0f}s for a {target}s slot. "
                                       f"{'Trim' if seconds > target else 'Add a fact or pick a shorter slot for'} the script and re-generate.")
        audio = {"status": "ready", "voice_id": voice, "model_id": model, "generated_at": iso(), **choice,
                 "text_hash": hashlib.sha256(text.encode()).hexdigest()[:16], "requested_by": actor, **stored}
    except Exception as exc:
        log.warning("audio generation failed for %s: %s", script_id, type(exc).__name__)
        msg = str(exc)[:300] if isinstance(exc, ValueError) else f"ElevenLabs error: {type(exc).__name__}: {str(exc)[:200]}"
        audio = {"status": "failed", "error": msg, "requested_by": actor, "generated_at": iso(), **choice}
    latest = await db.scripts.find_one({"id": script_id}, {"edited_text": 1, "original_text": 1})
    if audio["status"] == "ready" and ((latest or {}).get("edited_text") or (latest or {}).get("original_text") or "") != text:
        audio["outdated"] = True
    await db.scripts.update_one({"id": script_id}, {"$set": {"audio": audio}})
    await audit(actor, f"audio.{audio['status']}", "script", script_id, {"error": audio.get("error")})
