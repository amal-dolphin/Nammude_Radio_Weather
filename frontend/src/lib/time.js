export const userTz = Intl.DateTimeFormat().resolvedOptions().timeZone;

export function fmt(iso, tz, opts = {}) {
  if (!iso) return "—";
  return new Intl.DateTimeFormat("en-US", {
    timeZone: tz || userTz, month: "short", day: "numeric", hour: "numeric", minute: "2-digit", ...opts,
  }).format(new Date(iso));
}

export function fmtTime(iso, tz) {
  if (!iso) return "—";
  return new Intl.DateTimeFormat("en-US", { timeZone: tz || userTz, hour: "numeric", minute: "2-digit", timeZoneName: "short" })
    .format(new Date(iso));
}

export function fmtDay(iso, tz) {
  if (!iso) return "—";
  return new Intl.DateTimeFormat("en-US", { timeZone: tz || userTz, weekday: "short", month: "short", day: "numeric" })
    .format(new Date(iso));
}

export function ago(iso) {
  if (!iso) return "—";
  const s = Math.round((Date.now() - new Date(iso).getTime()) / 1000);
  const abs = Math.abs(s);
  const unit = abs < 60 ? [abs, "s"] : abs < 3600 ? [Math.round(abs / 60), "m"] : abs < 86400 ? [Math.round(abs / 3600), "h"] : [Math.round(abs / 86400), "d"];
  return s >= 0 ? `${unit[0]}${unit[1]} ago` : `in ${unit[0]}${unit[1]}`;
}

export const LANG = { en: "English", ml: "മലയാളം" };
const TZ_NAMES = {
  "America/New_York": "Eastern", "America/Detroit": "Eastern", "America/Indiana/Indianapolis": "Eastern", "America/Kentucky/Louisville": "Eastern",
  "America/Chicago": "Central", "America/Denver": "Mountain", "America/Boise": "Mountain", "America/Phoenix": "Arizona",
  "America/Los_Angeles": "Pacific", "America/Anchorage": "Alaska", "America/Juneau": "Alaska", "Pacific/Honolulu": "Hawaii",
};
export const tzLabel = (tz) => TZ_NAMES[tz] || (tz || "").split("/").pop().replace(/_/g, " ");
export const LANG_SHORT = { en: "ENG", ml: "MAL" };
export const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
export const wordCount = (t) => (t || "").trim().split(/\s+/).filter(Boolean).length;
export const WPS = { en: 2.5, ml: 1.7 };
export const actorName = (a) => (a ? a.name || a.email || a.user_id : "—");
