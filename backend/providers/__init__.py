import httpx


class ProviderError(Exception):
    """A provider call failed; message is safe to show (never contains credentials)."""


def describe_http_error(provider: str, exc: Exception) -> str:
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        try:
            body = exc.response.json()
            detail = body.get("title") or body.get("error_description") or body.get("message") or body.get("error") or ""
        except Exception:
            detail = "" if "<" in exc.response.text[:200] else exc.response.text[:200]
        if code == 429:
            return f"{provider}: HTTP 429 — too many requests right now; try again in a few minutes."
        if code in (401, 403):
            return f"{provider}: HTTP {code} — credentials rejected or this product is not enabled for the HERE account. {detail}".strip()
        return f"{provider}: HTTP {code} {detail}".strip()
    if isinstance(exc, httpx.TimeoutException):
        return f"{provider}: request timed out"
    if isinstance(exc, httpx.HTTPError):
        return f"{provider}: network error ({type(exc).__name__})"
    return f"{provider}: {type(exc).__name__}: {exc}"


def area_center(area: dict) -> tuple[float, float]:
    if area.get("geometry") == "bbox" and area.get("bbox"):
        b = area["bbox"]
        return (b["south"] + b["north"]) / 2, (b["west"] + b["east"]) / 2
    return area["lat"], area["lng"]
