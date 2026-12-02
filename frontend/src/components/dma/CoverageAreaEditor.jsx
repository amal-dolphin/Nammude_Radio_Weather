import { useState } from "react";
import { toast } from "sonner";
import { ChevronDown, Loader2, Sparkles, Trash2 } from "lucide-react";
import { useApi, errMsg } from "@/lib/api";
import { Input } from "@/components/ui/input";
import { Checkbox } from "@/components/ui/checkbox";
import { Button } from "@/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import ChipInput from "@/components/common/ChipInput";
import PlaceSearch from "@/components/dma/PlaceSearch";

let keySeq = 0;
const SIZES = [[5000, "Small — neighborhood (3 mi)"], [15000, "Medium — city (9 mi)"], [25000, "Large — metro core (15 mi)"],
  [40000, "Extra large — county (25 mi)"], [60000, "Regional (37 mi)"]];

export const blankArea = () => ({
  _key: `k${keySeq++}`, id: null, name: "", geometry: "circle", lat: "", lng: "", radius_m: 15000,
  bbox: { west: "", south: "", east: "", north: "" }, corridor_polyline: "", corridor_width_m: 500,
  roads: [], cities: [], neighborhoods: [], is_default: true,
});

export const toFormArea = (a) => ({ ...blankArea(), ...a, bbox: a.bbox || { west: "", south: "", east: "", north: "" },
  corridor_polyline: a.corridor_polyline || "" });

const num = (v) => (v === "" || v === null ? null : Number(v));

export const fromFormArea = ({ _key, ...a }) => ({
  ...a, id: a.id || null, lat: num(a.lat), lng: num(a.lng), radius_m: Number(a.radius_m), corridor_width_m: Number(a.corridor_width_m),
  bbox: a.geometry === "bbox" ? Object.fromEntries(Object.entries(a.bbox).map(([k, v]) => [k, num(v)])) : null,
  corridor_polyline: a.geometry === "corridor" ? a.corridor_polyline : null,
});

const L = ({ label, hint, children, className = "" }) => (
  <label className={`block ${className}`}>
    <div className="eyebrow mb-1">{label}</div>{children}
    {hint && <div className="mt-1 text-xs text-muted-foreground">{hint}</div>}
  </label>
);

const Advanced = ({ area, onChange, t }) => {
  const upd = (k) => (e) => onChange({ ...area, [k]: e.target.value });
  const updBox = (k) => (e) => onChange({ ...area, bbox: { ...area.bbox, [k]: e.target.value } });
  return (
    <div className="space-y-3 rounded-md border border-border bg-background p-3">
      <div className="grid gap-3 sm:grid-cols-4">
        <L label="Shape">
          <Select value={area.geometry} onValueChange={(v) => onChange({ ...area, geometry: v })}>
            <SelectTrigger data-testid={`${t}-geometry`}><SelectValue /></SelectTrigger>
            <SelectContent><SelectItem value="circle">Circle</SelectItem><SelectItem value="bbox">Bounding box</SelectItem><SelectItem value="corridor">Corridor</SelectItem></SelectContent>
          </Select>
        </L>
        <L label="Latitude"><Input value={area.lat} onChange={upd("lat")} data-testid={`${t}-lat`} /></L>
        <L label="Longitude"><Input value={area.lng} onChange={upd("lng")} data-testid={`${t}-lng`} /></L>
        <L label="Radius (meters)"><Input value={area.radius_m} onChange={upd("radius_m")} data-testid={`${t}-radius`} /></L>
      </div>
      {area.geometry === "bbox" && (
        <div className="grid gap-3 sm:grid-cols-4">
          {["west", "south", "east", "north"].map((k) => <L key={k} label={k}><Input value={area.bbox[k]} onChange={updBox(k)} data-testid={`${t}-bbox-${k}`} /></L>)}
        </div>
      )}
      {area.geometry === "corridor" && (
        <div className="grid gap-3 sm:grid-cols-[1fr_160px]">
          <L label="HERE flexible polyline"><Input value={area.corridor_polyline} onChange={upd("corridor_polyline")} className="font-mono-ui text-xs" data-testid={`${t}-polyline`} /></L>
          <L label="Width (m)"><Input value={area.corridor_width_m} onChange={upd("corridor_width_m")} data-testid={`${t}-corridor-width`} /></L>
        </div>
      )}
    </div>
  );
};

export default function CoverageAreaEditor({ area, index, onChange, onRemove, near }) {
  const api = useApi();
  const [suggesting, setSuggesting] = useState(false);
  const [showAdvanced, setShowAdvanced] = useState(false);
  const t = `area-${index}`;
  const located = area.lat !== "" && area.lat !== null && area.lng !== "" && area.lng !== null;

  const findRoads = async (target, fromPick) => {
    setSuggesting(true);
    try {
      const { roads } = (await api.post("/coverage/suggest-roads", fromFormArea(target))).data;
      const norm = (r) => r.split("(")[0].trim().toLowerCase();
      let added = 0;
      let found = false;
      onChange((prev) => {
        found = true;
        const have = new Set(prev.roads.map(norm));
        const fresh = roads.filter((r) => !have.has(norm(r)));
        added = fresh.length;
        return fresh.length ? { ...prev, roads: [...prev.roads, ...fresh] } : prev;
      });
      setTimeout(() => found && toast.success(added ? `Found ${added} main road(s)${fromPick ? ` for ${target.name}` : ""}. Review, then save.` : "No new main roads found for this area."), 0);
    } catch (e) { toast.error(errMsg(e)); }
    setSuggesting(false);
  };

  const pick = (p) => {
    const next = { ...area, name: p.kind === "city" ? `${p.name} area` : p.name, lat: p.lat, lng: p.lng, radius_m: p.radius_m, geometry: "circle",
      cities: [...new Set([...area.cities, p.kind === "county" ? null : p.city || p.name].filter(Boolean))],
      neighborhoods: p.kind === "neighborhood" ? [...new Set([...area.neighborhoods, p.name])] : area.neighborhoods };
    onChange(next);
    findRoads(next, true);
  };
  const sizeKnown = SIZES.some(([m]) => m === Number(area.radius_m));

  return (
    <div className="panel space-y-4 p-4" data-testid={`${t}-editor`}>
      <div className="grid gap-3 sm:grid-cols-[1fr_260px_auto]">
        <L label="Area — type a place in this market" hint={located ? "Found on the map." : "Pick a suggestion so we know where this area is."}>
          <PlaceSearch value={area.name} near={near} testId={`${t}-name`} onText={(name) => onChange({ ...area, name })} onPick={pick} />
        </L>
        <L label="Area size">
          <Select value={String(area.radius_m)} onValueChange={(v) => onChange({ ...area, radius_m: Number(v), geometry: "circle" })}>
            <SelectTrigger data-testid={`${t}-size`}><SelectValue /></SelectTrigger>
            <SelectContent>
              {SIZES.map(([m, label]) => <SelectItem key={m} value={String(m)}>{label}</SelectItem>)}
              {!sizeKnown && <SelectItem value={String(area.radius_m)}>Custom ({Math.round(area.radius_m / 1609)} mi)</SelectItem>}
            </SelectContent>
          </Select>
        </L>
        <div className="flex items-end gap-3">
          <label className="flex h-10 items-center gap-2 text-sm" title="Pre-selected on the Generate page">
            <Checkbox checked={area.is_default} onCheckedChange={(v) => onChange({ ...area, is_default: !!v })} data-testid={`${t}-default`} />Use by default
          </label>
          {onRemove && <Button variant="ghost" size="icon" onClick={onRemove} data-testid={`${t}-remove`} aria-label="Remove area"><Trash2 className="h-4 w-4 text-bad" /></Button>}
        </div>
      </div>
      <L label="Main roads to watch" hint="Press Enter after each road. Remove with ×.">
        <ChipInput value={area.roads} onChange={(roads) => onChange({ ...area, roads })} placeholder="e.g. I-45" testId={`${t}-roads`} />
      </L>
      <button type="button" onClick={() => findRoads(area)} disabled={suggesting || !located} data-testid={`${t}-suggest-roads`}
        className="-mt-2 inline-flex items-center gap-1 text-xs font-semibold text-primary hover:underline disabled:opacity-50">
        {suggesting ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />}Find main roads automatically
      </button>
      <div className="grid gap-3 sm:grid-cols-2">
        <L label="Cities mentioned on air"><ChipInput value={area.cities} onChange={(cities) => onChange({ ...area, cities })} placeholder="e.g. Sugar Land" testId={`${t}-cities`} /></L>
        <L label="Neighborhoods"><ChipInput value={area.neighborhoods} onChange={(neighborhoods) => onChange({ ...area, neighborhoods })} placeholder="e.g. Midtown" testId={`${t}-neighborhoods`} /></L>
      </div>
      <button type="button" onClick={() => setShowAdvanced((s) => !s)} data-testid={`${t}-advanced-toggle`}
        className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground">
        <ChevronDown className={`h-3.5 w-3.5 transition-transform ${showAdvanced ? "rotate-180" : ""}`} />Advanced (exact coordinates, box or route shape)
      </button>
      {showAdvanced && <Advanced area={area} onChange={onChange} t={t} />}
    </div>
  );
}
