import { useEffect, useMemo, useState } from "react";
import { useNavigate, Link } from "react-router-dom";
import { toast } from "sonner";
import { Check, Loader2, Settings2, X, Zap } from "lucide-react";
import { useApi, errMsg } from "@/lib/api";
import { LANG } from "@/lib/time";
import { SetupBanner } from "@/components/common/SetupBanner";
import { StatusPill } from "@/components/common/StatusPill";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import MarketPicker from "@/components/generate/MarketPicker";
import VoiceChoice from "@/components/voice/VoiceChoice";
import Section from "@/components/common/Section";
import CoverageSummary from "@/components/common/CoverageSummary";
import { useMe } from "@/context/MeContext";

const STAGES = [
  ["queued", "Starting"], ["loading_settings", "Loading market settings"], ["fetching_data", "Getting traffic, weather & news"],
  ["ranking_facts", "Picking the most important items"], ["writing_script", "Writing the script"], ["done", "Ready for review"],
];
const DONE = ["succeeded", "failed", "partial", "skipped"];
const LENGTHS = [[60, "60 sec"], [90, "90 sec"], [120, "2 min"], [150, "2½ min"]];
const PARTS = [["traffic", "Traffic"], ["weather", "Weather"], ["news", "Local news"]];
const voiceKey = (dmaId, lang) => `airdesk:voice:${dmaId}:${lang}`;

const Progress = ({ job }) => {
  const idx = STAGES.findIndex(([k]) => k === job.stage);
  const failed = job.status === "failed";
  return (
    <div className="panel p-5" data-testid="generation-progress">
      <div className="mb-4 flex items-center justify-between">
        <div className="font-semibold">Writing your update</div>
        <StatusPill status={job.status} testId="job-status" />
      </div>
      <ol className="space-y-3">
        {STAGES.map(([k, label], i) => {
          const done = i < idx || (i === idx && DONE.includes(job.status));
          const active = i === idx && !DONE.includes(job.status);
          return (
            <li key={k} className="flex items-center gap-3 text-sm">
              {done ? (failed && i === STAGES.length - 1 ? <X className="h-4 w-4 text-bad" /> : <Check className="h-4 w-4 text-ok" />)
                : active ? <Loader2 className="h-4 w-4 animate-spin text-primary" /> : <span className="h-4 w-4 rounded-full border border-border" />}
              <span className={active ? "text-foreground" : done ? "text-muted-foreground" : "text-muted-foreground/60"}>{label}</span>
            </li>
          );
        })}
      </ol>
      {job.errors?.length > 0 && (
        <div className="mt-4 rounded border border-bad/40 bg-bad/10 p-3 text-sm text-bad" data-testid="job-errors">{job.errors.map((e, i) => <div key={i}>{e}</div>)}</div>
      )}
      {DONE.includes(job.status) && job.script_ids?.[0] && (
        <Link to={`/scripts/${job.script_ids[0]}`}><Button className="mt-4 w-full" data-testid="open-script-btn">Open script</Button></Link>
      )}
    </div>
  );
};

const Pills = ({ options, value, onChange, testPrefix }) => (
  <div className="flex flex-wrap gap-2">
    {options.map(([v, label]) => (
      <button key={v} type="button" onClick={() => onChange(v)} data-testid={`${testPrefix}-${v}`}
        className={`rounded-md border px-4 py-2 text-sm transition-colors ${value === v ? "border-primary bg-primary/15 text-primary" : "border-border hover:bg-accent"}`}>{label}</button>
    ))}
  </div>
);

const Step = ({ n, title, children }) => (
  <div className="flex gap-4">
    <div className="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-primary/15 text-xs font-semibold text-primary">{n}</div>
    <div className="min-w-0 flex-1"><div className="mb-2 text-sm font-semibold">{title}</div>{children}</div>
  </div>
);

const Row = ({ k, v, testId }) => (
  <div className="flex justify-between gap-4 border-t border-border py-2 text-sm first:border-t-0">
    <span className="text-muted-foreground">{k}</span><span className="text-right font-medium" data-testid={testId}>{v}</span>
  </div>
);

const Summary = ({ dma, chosenAreas, language, voice, duration, parts }) => (
  <div className="panel p-5" data-testid="generate-summary">
    <div className="eyebrow mb-2">Your update</div>
    <div className="mb-3 text-lg font-semibold">{dma.name}</div>
    <CoverageSummary areas={chosenAreas} testId="summary-coverage" />
    <div className="mt-4">
      <Row k="Language" v={LANG[language]} testId="summary-language" />
      <Row k="Voice" v={voice ? voice[0].toUpperCase() + voice.slice(1) : "—"} testId="summary-voice" />
      <Row k="Length" v={LENGTHS.find(([n]) => n === duration)?.[1]} testId="summary-duration" />
      {dma.content_mix?.[String(duration)] && (
        <Row k="Items" testId="summary-mix" v={PARTS.filter(([k]) => parts[k]).map(([k, l]) => `${dma.content_mix[String(duration)][k]} ${l.toLowerCase()}`).join(" · ") || "—"} />
      )}
      <Row k="Includes" v={PARTS.filter(([k]) => parts[k]).map(([, l]) => l).join(", ") || "—"} testId="summary-parts" />
      <Row k="Automatic" v={dma.next_update} testId="summary-next-run" />
    </div>
  </div>
);

export default function Generate() {
  const api = useApi();
  const navigate = useNavigate();
  const { isAdmin } = useMe();
  const [dmas, setDmas] = useState([]);
  const [catalog, setCatalog] = useState([]);
  const [busySlug, setBusySlug] = useState(null);
  const [dmaId, setDmaId] = useState("");
  const [areas, setAreas] = useState([]);
  const [language, setLanguage] = useState("en");
  const [voice, setVoiceState] = useState("female");
  const [duration, setDuration] = useState(60);
  const [parts, setParts] = useState({ traffic: true, weather: true, news: true });
  const [job, setJob] = useState(null);
  const [busy, setBusy] = useState(false);
  const [hosts, setHosts] = useState({ incoming_host: "", attribution: false });
  const dma = useMemo(() => dmas.find((d) => d.id === dmaId), [dmas, dmaId]);

  useEffect(() => {
    api.get("/dmas").then((r) => { setDmas(r.data); if (r.data[0]) setDmaId(r.data[0].id); }).catch((e) => toast.error(errMsg(e)));
    if (isAdmin) api.get("/dma-catalog").then((r) => setCatalog(r.data)).catch((e) => toast.error(errMsg(e)));
  }, [api, isAdmin]);

  const setupMarket = async (c) => {
    setBusySlug(c.slug);
    try {
      const d = (await api.post(`/dma-catalog/${c.slug}/setup`)).data;
      setDmas((list) => [...list.filter((x) => x.id !== d.id), d].sort((a, b) => a.name.localeCompare(b.name)));
      setCatalog((list) => list.map((x) => (x.slug === c.slug ? { ...x, configured_id: d.id } : x)));
      setDmaId(d.id);
      toast.success(`${d.name} is ready.`);
    } catch (e) { toast.error(errMsg(e)); }
    setBusySlug(null);
  };

  useEffect(() => {
    if (!dma) return;
    setAreas(dma.coverage_areas.filter((a) => a.is_default).map((a) => a.id));
    if (!dma.languages.includes(language)) setLanguage(dma.languages[0]);
    setDuration(dma.default_duration || 60);
    setHosts({ incoming_host: dma.incoming_host || "", attribution: !!dma.news_attribution });
  }, [dma]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!dma) return;
    setVoiceState(localStorage.getItem(voiceKey(dma.id, language)) || dma.default_voices?.[language] || "female");
  }, [dma, language]);
  const setVoice = (g) => { setVoiceState(g); if (dma) localStorage.setItem(voiceKey(dma.id, language), g); };

  useEffect(() => {
    if (!job || DONE.includes(job.status)) return;
    const t = setTimeout(async () => {
      try {
        const j = (await api.get(`/jobs/${job.id}`)).data;
        setJob(j);
        if (j.status === "succeeded" && j.script_ids?.[0]) navigate(`/scripts/${j.script_ids[0]}`);
      } catch (e) {
        const tries = (job._pollErrors || 0) + 1;
        if (tries >= 5) { toast.error(errMsg(e)); setJob(null); } else setJob({ ...job, _pollErrors: tries });
      }
    }, 1500);
    return () => clearTimeout(t);
  }, [job, api, navigate]);

  const submit = async () => {
    if (!Object.values(parts).some(Boolean)) return toast.error("Choose at least one: Traffic, Weather or Local news.");
    setBusy(true);
    try {
      const r = await api.post("/generate", { dma_id: dmaId, coverage_area_ids: areas, language, duration, voice, sections: parts, ...hosts });
      setJob(r.data);
    } catch (e) { toast.error(errMsg(e)); }
    setBusy(false);
  };
  const toggleArea = (id) => setAreas((a) => (a.includes(id) ? a.filter((x) => x !== id) : [...a, id]));
  const running = job && !DONE.includes(job.status);
  const chosenAreas = dma ? dma.coverage_areas.filter((a) => (areas.length ? areas.includes(a.id) : a.is_default !== false)) : [];

  return (
    <div className="fade-in" data-testid="generate-page">
      <div className="eyebrow">Daily update</div>
      <h1 className="mb-6 text-2xl font-semibold">Generate Now</h1>
      <SetupBanner />
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-[minmax(0,1fr)_380px]">
        <div className="panel min-w-0 space-y-7 p-5">
          <Step n={1} title="Market">
            <MarketPicker dmas={dmas} catalog={catalog} value={dmaId} onSelect={setDmaId} onSetup={setupMarket} isAdmin={isAdmin} busySlug={busySlug} />
            {dma && isAdmin && (
              <Link to={`/settings/dmas?dma=${dma.id}`} data-testid="edit-coverage-link" className="mt-2 inline-flex items-center gap-1 text-xs font-semibold text-primary hover:underline">
                <Settings2 className="h-3.5 w-3.5" />Market settings
              </Link>
            )}
          </Step>
          {dma && <Step n={2} title="Language"><Pills options={dma.languages.map((l) => [l, LANG[l]])} value={language} onChange={setLanguage} testPrefix="lang" /></Step>}
          {dma && <Step n={3} title="Voice"><VoiceChoice language={language} value={voice} onChange={setVoice} testPrefix="generate-voice" /></Step>}
          <Step n={dma ? 4 : 2} title="Length"><Pills options={LENGTHS} value={duration} onChange={setDuration} testPrefix="duration" /></Step>
          {dma && (
            <Step n={5} title="Include">
              <div className="flex flex-wrap gap-4">
                {PARTS.map(([k, l]) => (
                  <label key={k} className="flex items-center gap-2 text-sm">
                    <Checkbox checked={parts[k]} onCheckedChange={(v) => setParts({ ...parts, [k]: !!v })} data-testid={`include-${k}`} />{l}
                  </label>
                ))}
              </div>
            </Step>
          )}
          {dma && (
            <Section title="More options" hint="Coverage areas, host name and news credits" testId="generate-more-options">
              <div className="space-y-4">
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                  {dma.coverage_areas.map((a) => (
                    <label key={a.id} className="flex min-w-0 cursor-pointer items-start gap-3 rounded-md border border-border p-3 hover:bg-accent">
                      <Checkbox checked={areas.includes(a.id)} onCheckedChange={() => toggleArea(a.id)} data-testid={`area-checkbox-${a.id}`} />
                      <div className="min-w-0"><div className="text-sm font-medium">{a.name}</div>
                        <div className="truncate text-xs text-muted-foreground">{a.roads.slice(0, 4).join(", ")}</div></div>
                    </label>
                  ))}
                </div>
                <label className="block sm:max-w-xs"><div className="eyebrow mb-1.5">Incoming host</div>
                  <Input value={hosts.incoming_host} maxLength={40} placeholder="Optional" onChange={(e) => setHosts({ ...hosts, incoming_host: e.target.value })} data-testid="generate-incoming-host" /></label>
                <label className="flex items-center gap-2 text-sm">
                  <Checkbox checked={hosts.attribution} onCheckedChange={(v) => setHosts({ ...hosts, attribution: !!v })} data-testid="generate-attribution-checkbox" />
                  Say the news source on air
                </label>
              </div>
            </Section>
          )}
          <Step n={dma ? 6 : 3} title="Go">
            <Button size="lg" className="w-full sm:w-auto" disabled={!dma || busy || running} onClick={submit} data-testid="generate-now-btn">
              {running ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : <Zap className="mr-2 h-4 w-4" />}Generate Now
            </Button>
          </Step>
        </div>
        <div className="space-y-4">
          {dma && <Summary dma={dma} chosenAreas={chosenAreas} language={language} voice={voice} duration={duration} parts={parts} />}
          {job && <Progress job={job} />}
        </div>
      </div>
    </div>
  );
}
