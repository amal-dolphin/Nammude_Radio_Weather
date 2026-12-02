"""Printable PDF of a script for the studio (WeasyPrint shapes Malayalam correctly via HarfBuzz)."""
from html import escape
from pathlib import Path
from zoneinfo import ZoneInfo

try:
    from backend.core import parse_iso
except ModuleNotFoundError:
    from core import parse_iso

FONTS = Path(__file__).parent / "fonts"
LANG = {"en": "English", "ml": "Malayalam"}


def _when(value: str | None, tz: str) -> str:
    dt = parse_iso(value)
    return dt.astimezone(ZoneInfo(tz)).strftime("%a %b %d, %Y · %I:%M %p %Z") if dt else "—"


def _who(actor: dict | None) -> str:
    return escape(actor.get("name") or actor.get("email") or "—") if actor else "—"


def build_html(s: dict) -> str:
    tz = s["timezone"]
    text = s.get("edited_text") or s.get("original_text") or ""
    used = set(s.get("included_fact_ids") or [])
    facts = "".join(f"<li><b>{escape(f['id'])}</b> {escape(f['text'])}<br><span class='muted'>{escape(f['provider'])} · source {_when(f.get('source_time'), tz)}</span></li>"
                    for f in s.get("facts") or [] if f["id"] in used)
    notes = "".join(f"<li>{escape(n)}</li>" for n in s.get("producer_notes") or [])
    paras = "".join(f"<p>{escape(p)}</p>" for p in text.split("\n") if p.strip())
    status = {"approved": "APPROVED", "read": "READ ON AIR"}.get(s["status"], "NOT APPROVED — FOR REVIEW ONLY")
    return f"""<!doctype html><html lang="{s['language']}"><head><meta charset="utf-8"><style>
@font-face {{ font-family: Plex; src: url('{(FONTS / "IBMPlexSans-Regular.ttf").as_uri()}'); }}
@font-face {{ font-family: NotoML; src: url('{(FONTS / "NotoSansMalayalam.ttf").as_uri()}'); }}
@page {{ size: Letter; margin: 18mm 16mm; @bottom-right {{ content: "Page " counter(page) " of " counter(pages); font: 8pt Plex; color: #777; }} }}
body {{ font-family: Plex, NotoML, sans-serif; color: #111; font-size: 10pt; }}
.top {{ display: flex; justify-content: space-between; border-bottom: 2px solid #111; padding-bottom: 6px; }}
.eyebrow {{ font-size: 8pt; letter-spacing: .08em; text-transform: uppercase; color: #555; }}
.status {{ font-weight: bold; font-size: 9pt; padding: 3px 8px; border: 1.5px solid {'#178a4c' if s['status'] in ('approved', 'read') else '#c0392b'};
  color: {'#178a4c' if s['status'] in ('approved', 'read') else '#c0392b'}; }}
h1 {{ font-size: 16pt; margin: 12px 0 4px; }}
.meta td {{ padding: 2px 12px 2px 0; font-size: 9pt; }} .meta td:first-child {{ color: #555; }}
.script {{ font-family: {'NotoML, Plex' if s['language'] == 'ml' else 'Plex, NotoML'}, sans-serif; font-size: 15pt; line-height: 1.6;
  border: 1px solid #ccc; padding: 12px 14px; margin: 14px 0; }}
.muted {{ color: #666; font-size: 8pt; }} ul {{ padding-left: 16px; }} li {{ margin-bottom: 5px; }}
</style></head><body>
<div class="top"><div><div class="eyebrow">{escape(s.get('station_name') or '')} Traffic &amp; Weather</div>
<div><b>{escape(s['dma_name'])}</b> · {escape(', '.join(s.get('coverage_area_names') or []))}</div></div><div class="status">{status}</div></div>
<h1>{escape(s.get('headline') or 'Traffic & weather')}</h1>
<table class="meta">
<tr><td>Broadcast slot</td><td>{_when(s['broadcast_time'], tz)}</td></tr>
<tr><td>Language / length</td><td>{LANG.get(s['language'], s['language'])} · {s['duration']} s (est. {s.get('estimated_seconds') or '—'} s)</td></tr>
<tr><td>Generated</td><td>{_who(s.get('generated_by'))} · {_when(s.get('generated_at'), tz)}</td></tr>
<tr><td>Edited</td><td>{_who(s.get('edited_by')) if s.get('edited_by') else '—'}{' · ' + _when(s.get('edited_at'), tz) if s.get('edited_at') else ''}</td></tr>
<tr><td>Approved</td><td>{_who(s.get('approved_by')) if s.get('approved_by') else '—'}{' · ' + _when(s.get('approved_at'), tz) if s.get('approved_at') else ''}</td></tr>
</table>
<div class="script">{paras}</div>
{f'<div class="eyebrow">Producer notes</div><ul>{notes}</ul>' if notes else ''}
{f'<div class="eyebrow">Sources used</div><ul>{facts}</ul>' if facts else ''}
<p class="muted">Script ID {escape(s['id'])}</p>
</body></html>"""


def render_pdf(s: dict) -> bytes:
    from weasyprint import HTML
    return HTML(string=build_html(s)).write_pdf()
