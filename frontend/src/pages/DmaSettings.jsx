import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { toast } from "sonner";
import { Plus, Trash2 } from "lucide-react";
import { useApi, errMsg } from "@/lib/api";
import { LANG, tzLabel } from "@/lib/time";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { Checkbox } from "@/components/ui/checkbox";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import CoverageAreaEditor, { toFormArea, fromFormArea, blankArea } from "@/components/dma/CoverageAreaEditor";
import ScheduleEditor from "@/components/dma/ScheduleEditor";
import VoicePicker from "@/components/dma/VoicePicker";
import ChipInput from "@/components/common/ChipInput";
import PronunciationEditor from "@/components/dma/PronunciationEditor";
import MarketPicker from "@/components/generate/MarketPicker";
import VoiceChoice from "@/components/voice/VoiceChoice";
import Section from "@/components/common/Section";
import CoverageSummary from "@/components/common/CoverageSummary";
import ConfirmDelete from "@/components/common/ConfirmDelete";
import ContentMix from "@/components/dma/ContentMix";

const VOICE_SLOTS = [["en_male", "English male"], ["en_female", "English female"], ["ml_male", "Malayalam male"], ["ml_female", "Malayalam female"]];
const LENGTHS = [[60, "60 seconds"], [90, "90 seconds"], [120, "2 minutes"], [150, "2½ minutes"]];
const US_ZONES = ["America/New_York", "America/Detroit", "America/Indiana/Indianapolis", "America/Kentucky/Louisville", "America/Chicago",
  "America/Denver", "America/Boise", "America/Phoenix", "America/Los_Angeles", "America/Anchorage", "America/Juneau", "Pacific/Honolulu"];

const toForm = (d) => ({ ...d, dma_id: d.id, voices: { ...(d.voices || {}) }, news_sources: d.news_sources || [], incoming_host: d.incoming_host || "",
  outgoing_host: d.outgoing_host || "", news_attribution: !!d.news_attribution, pronunciations: d.pronunciations || [],
  default_voices: { en: "female", ml: "female", ...(d.default_voices || {}) }, coverage_areas: d.coverage_areas.map(toFormArea) });

const Field = ({ label, children, hint, as: Tag = "label" }) => (
  <Tag className="block">
    <div className="eyebrow mb-1.5">{label}</div>
    {children}
    {hint && <div className="mt-1 text-xs text-muted-foreground">{hint}</div>}
  </Tag>
);

const blank = (v) => v === "" || v === null || v === undefined || Number.isNaN(Number(v));
const validate = (form) => {
  if (form.name.trim().length < 2) return "Give the market a name.";
  if (!form.languages.length) return "Pick at least one language.";
  for (const [i, a] of form.coverage_areas.entries()) {
    const label = `Area ${i + 1}${a.name ? ` (${a.name})` : ""}`;
    if (!a.name.trim()) return `${label}: type a place name and pick it from the suggestions.`;
    if (blank(a.lat) || blank(a.lng)) return `${label}: pick a place from the suggestions so we know where it is.`;
    if (a.geometry === "bbox" && Object.values(a.bbox).some(blank)) return `${label}: fill in all four box edges under Advanced, or switch the shape back to Circle.`;
    if (a.geometry === "corridor" && !a.corridor_polyline.trim()) return `${label}: add the route line under Advanced, or switch the shape back to Circle.`;
  }
  return null;
};

const Basic = ({ form, set }) => {
  const upd = (k) => (e) => set({ ...form, [k]: e.target.value });
  const toggleLang = (l) => set({ ...form, languages: form.languages.includes(l) ? form.languages.filter((x) => x !== l) : [...form.languages, l] });
  return (
    <div className="panel space-y-5 p-5" data-testid="basic-settings">
      <div>
        <div className="eyebrow">Basic settings</div>
        <div className="text-xl font-semibold" data-testid="dma-market-name">{form.name}</div>
        <div className="text-sm text-muted-foreground" data-testid="dma-timezone-label">{tzLabel(form.timezone)} time</div>
      </div>
      <Field as="div" label="This update covers"><CoverageSummary areas={form.coverage_areas.filter((a) => a.name)} testId="dma-coverage-summary" /></Field>
      <div className="grid gap-5 sm:grid-cols-2">
        <Field label="Station name"><Input value={form.station_name} onChange={upd("station_name")} placeholder="e.g. Nammude Radio" data-testid="dma-station-input" /></Field>
        <Field label="Incoming host" hint="Script opens: “Thanks, [name]. First, traffic.” Leave empty to skip."><Input value={form.incoming_host} onChange={upd("incoming_host")} maxLength={40} placeholder="Optional" data-testid="dma-incoming-host-input" /></Field>
        <Field as="div" label="Languages">
          <div className="flex gap-4 pt-1">
            {[["en", "English"], ["ml", "Malayalam"]].map(([l, n]) => (
              <label key={l} className="flex items-center gap-2 text-sm">
                <Checkbox checked={form.languages.includes(l)} onCheckedChange={() => toggleLang(l)} data-testid={`dma-lang-${l}`} />{n}
              </label>
            ))}
          </div>
        </Field>
        <Field label="Default update length">
          <Select value={String(form.default_duration)} onValueChange={(v) => set({ ...form, default_duration: Number(v) })}>
            <SelectTrigger data-testid="dma-duration-select"><SelectValue /></SelectTrigger>
            <SelectContent>{LENGTHS.map(([n, l]) => <SelectItem key={n} value={String(n)}>{l}</SelectItem>)}</SelectContent>
          </Select>
        </Field>
      </div>
      {form.languages.map((l) => (
        <Field as="div" key={l} label={`Default voice · ${LANG[l]}`}>
          <VoiceChoice language={l} value={form.default_voices[l]} testPrefix={`dma-default-voice-${l}`}
            onChange={(g) => set({ ...form, default_voices: { ...form.default_voices, [l]: g } })} />
        </Field>
      ))}
      <Field as="div" label="What goes in each update">
        <ContentMix value={form.content_mix || {}} onChange={(v) => set({ ...form, content_mix: v })} />
      </Field>
    </div>
  );
};

const Coverage = ({ form, set }) => {
  const setArea = (key, upd) => set((f) => ({ ...f, coverage_areas: f.coverage_areas.map((x) => (x._key === key ? (typeof upd === "function" ? upd(x) : upd) : x)) }));
  const anchor = form.coverage_areas.find((a) => !blank(a.lat) && !blank(a.lng));
  const nearKey = anchor ? `${anchor.lat},${anchor.lng}` : "";
  const near = useMemo(() => (nearKey ? { lat: Number(nearKey.split(",")[0]), lng: Number(nearKey.split(",")[1]) } : null), [nearKey]);
  return (
    <Section title="Customize coverage" hint="Optional. Add or change the cities and roads this market watches." testId="customize-coverage">
      <div className="space-y-3">
        {form.coverage_areas.map((a, i) => (
          <CoverageAreaEditor key={a._key} area={a} index={i} near={near} onChange={(x) => setArea(a._key, x)}
            onRemove={form.coverage_areas.length > 1 ? () => set({ ...form, coverage_areas: form.coverage_areas.filter((_, j) => j !== i) }) : null} />
        ))}
        <Button size="sm" variant="outline" onClick={() => set({ ...form, coverage_areas: [...form.coverage_areas, blankArea()] })} data-testid="add-area-btn">
          <Plus className="mr-1 h-4 w-4" />Add a city or area
        </Button>
      </div>
    </Section>
  );
};

const Advanced = ({ form, set, onDelete }) => {
  const upd = (k) => (e) => set({ ...form, [k]: e.target.value });
  return (
    <Section title="Advanced settings" hint="Most stations never need these." testId="advanced-settings">
      <div className="grid gap-5 sm:grid-cols-2">
        <Field label="Market name"><Input value={form.name} onChange={upd("name")} data-testid="dma-name-input" /></Field>
        <Field label="Time zone" hint="Set automatically from the market.">
          <Select value={form.timezone} onValueChange={(v) => set({ ...form, timezone: v })}>
            <SelectTrigger data-testid="dma-timezone-input"><SelectValue /></SelectTrigger>
            <SelectContent>
              {US_ZONES.map((z) => <SelectItem key={z} value={z}>{tzLabel(z)} ({z.split("/").pop().replace(/_/g, " ")})</SelectItem>)}
              {!US_ZONES.includes(form.timezone) && <SelectItem value={form.timezone}>{form.timezone}</SelectItem>}
            </SelectContent>
          </Select>
        </Field>
        <Field label="Units">
          <Select value={form.units} onValueChange={(v) => set({ ...form, units: v })}>
            <SelectTrigger data-testid="dma-units-select"><SelectValue /></SelectTrigger>
            <SelectContent><SelectItem value="imperial">°F · mph</SelectItem><SelectItem value="metric">°C · km/h</SelectItem></SelectContent>
          </Select>
        </Field>
        <Field label="Custom sign-off (optional)"><Input value={form.sign_off} onChange={upd("sign_off")} data-testid="dma-signoff-input" /></Field>
        <Field label="Station style"><Textarea value={form.station_style} onChange={upd("station_style")} placeholder="e.g. upbeat, family-friendly" data-testid="dma-style-input" /></Field>
        <Field label="Pronunciation notes for the writer"><Textarea value={form.pronunciation_notes} onChange={upd("pronunciation_notes")} data-testid="dma-pronunciation-input" /></Field>
        <Field as="div" label="Approved news outlets" hint="Only these outlets are used. Leave empty to allow any local outlet.">
          <ChipInput value={form.news_sources} onChange={(v) => set({ ...form, news_sources: v })} placeholder="Type an outlet and press Enter" testId="dma-news-sources" />
        </Field>
        <label className="flex items-center gap-2 self-center text-sm" data-testid="dma-attribution">
          <Checkbox checked={form.news_attribution} onCheckedChange={(v) => set({ ...form, news_attribution: !!v })} data-testid="dma-attribution-checkbox" />
          Say the news source on air (e.g. “according to KHOU”)
        </label>
        <Field as="div" label="Voice pronunciation fixes" hint="Fix names the voice says wrong. Audio only; the script stays as written.">
          <PronunciationEditor value={form.pronunciations} onChange={(v) => set({ ...form, pronunciations: v })} />
        </Field>
        <div className="space-y-3 sm:col-span-2">
          <div className="eyebrow">Voice provider overrides</div>
          <div className="grid gap-3 sm:grid-cols-2">
            {VOICE_SLOTS.map(([key, label]) => (
              <Field as="div" key={key} label={label}>
                <VoicePicker value={form.voices[key] || ""} gender={key.split("_")[1]} slot={key}
                  onChange={(v) => set({ ...form, voices: { ...form.voices, [key]: v } })} testId={`dma-voice-${key}`} />
              </Field>
            ))}
          </div>
        </div>
        <div className="sm:col-span-2">
          <Button variant="ghost" className="text-bad" onClick={onDelete} data-testid="delete-dma-btn"><Trash2 className="mr-2 h-4 w-4" />Remove this market</Button>
        </div>
      </div>
    </Section>
  );
};

export default function DmaSettings() {
  const api = useApi();
  const [params] = useSearchParams();
  const [dmas, setDmas] = useState([]);
  const [catalog, setCatalog] = useState([]);
  const [busySlug, setBusySlug] = useState(null);
  const [selected, setSelected] = useState(params.get("dma"));
  const [form, setForm] = useState(null);
  const [saving, setSaving] = useState(false);
  const [toDelete, setToDelete] = useState(null);

  const load = async (pick) => {
    const list = (await api.get("/dmas")).data;
    setDmas(list);
    const d = list.find((x) => x.id === (pick || selected)) || list[0];
    setSelected(d?.id || null);
    setForm(d ? toForm(d) : null);
  };
  useEffect(() => {
    load().catch((e) => toast.error(errMsg(e)));
    api.get("/dma-catalog").then((r) => setCatalog(r.data)).catch((e) => toast.error(errMsg(e)));
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const setup = async (c) => {
    setBusySlug(c.slug);
    try {
      const d = (await api.post(`/dma-catalog/${c.slug}/setup`)).data;
      setCatalog((list) => list.map((x) => (x.slug === c.slug ? { ...x, configured_id: d.id } : x)));
      toast.success(`${d.name} is ready with ${d.coverage_areas.length} area(s).`);
      await load(d.id);
    } catch (e) { toast.error(errMsg(e)); }
    setBusySlug(null);
  };
  const save = async () => {
    const problem = validate(form);
    if (problem) return toast.error(problem);
    setSaving(true);
    const body = { ...form, coverage_areas: form.coverage_areas.map(fromFormArea),
      voices: Object.fromEntries(VOICE_SLOTS.map(([k]) => [k, form.voices[k] || null])) };
    try {
      await api.put(`/dmas/${form.dma_id}`, body);
      toast.success("Market saved");
      await load(form.dma_id);
    } catch (e) { toast.error(errMsg(e)); }
    setSaving(false);
  };
  const remove = async () => {
    const d = toDelete;
    try {
      await api.delete(`/dmas/${d.id}`);
      toast.success(`${d.name} deleted`);
      setCatalog((list) => list.map((x) => (x.configured_id === d.id ? { ...x, configured_id: null } : x)));
      if (selected === d.id) setSelected(null);
      await load(selected === d.id ? undefined : selected);
    } catch (e) { toast.error(errMsg(e)); throw e; }
  };
  const current = dmas.find((d) => d.id === selected);

  return (
    <div className="fade-in" data-testid="dma-settings-page">
      <div className="eyebrow">Admin setup</div>
      <h1 className="mb-1 text-2xl font-semibold">Markets</h1>
      <p className="mb-6 text-sm text-muted-foreground">Set up each market once. RJs then just pick the market and press Generate Now.</p>
      <div className="grid gap-6 lg:grid-cols-[260px_1fr]">
        <div className="space-y-2">
          {dmas.map((d) => (
            <div key={d.id} className={`flex items-stretch rounded-md border transition-colors ${selected === d.id ? "border-primary bg-primary/10" : "border-border hover:bg-accent"}`}>
              <button onClick={() => { setSelected(d.id); setForm(toForm(d)); }} data-testid={`dma-list-item-${d.id}`} className="min-w-0 flex-1 p-3 text-left text-sm">
                <div className="font-medium">{d.name}</div>
                <div className="text-xs text-muted-foreground">{d.timezone_label} time · {d.schedule?.enabled ? "Auto on" : "Auto off"}</div>
              </button>
              <button onClick={() => setToDelete(d)} title={`Delete ${d.name}`} data-testid={`dma-delete-${d.id}`}
                className="px-3 text-muted-foreground transition-colors hover:text-bad"><Trash2 className="h-4 w-4" /></button>
            </div>
          ))}
          <div className="pt-2">
            <div className="eyebrow mb-1.5">Add a market</div>
            <MarketPicker dmas={[]} catalog={catalog} value="" onSelect={() => {}} onSetup={setup} isAdmin busySlug={busySlug}
              testId="add-market-select" placeholder="Search U.S. markets…" />
          </div>
        </div>
        <div className="space-y-4">
          {!form && <div className="panel p-6 text-sm text-muted-foreground" data-testid="no-markets">Search for your market on the left to add it.</div>}
          {form && <Basic form={form} set={setForm} />}
          {form && <Coverage form={form} set={setForm} />}
          {form && <Advanced form={form} set={setForm} onDelete={() => setToDelete(current)} />}
          {form && <Button onClick={save} disabled={saving} data-testid="save-dma-btn">Save market settings</Button>}
          {current && <ScheduleEditor dma={current} duration={form?.default_duration || current.default_duration || 60} onSaved={() => load(current.id)} />}
        </div>
      </div>
      <ConfirmDelete open={!!toDelete} onOpenChange={(v) => !v && setToDelete(null)} title={`Delete ${toDelete?.name || "market"}?`}
        warning="Its settings, coverage and automatic updates will be removed. Scripts already written stay in History." onConfirm={remove} testId="confirm-delete-market" />
    </div>
  );
}
