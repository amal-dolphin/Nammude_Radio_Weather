import { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { AlertTriangle, CalendarClock, Loader2, Mic, RefreshCw, Volume2, VolumeX } from "lucide-react";
import { useApi, errMsg } from "@/lib/api";
import { fmtTime, fmtDay, userTz, LANG_SHORT, actorName, tzLabel } from "@/lib/time";
import { StatusPill, Tag } from "@/components/common/StatusPill";
import { SetupBanner } from "@/components/common/SetupBanner";
import { Button } from "@/components/ui/button";

const METRICS = [
  ["ready", "Approved · Ready", "text-ok"],
  ["pending", "Ready", "text-ok"],
  ["delayed", "Delayed", "text-late"],
  ["failed", "Failed", "text-bad"],
  ["read", "Read on air", "text-cyan"],
];

const AutoBadge = ({ d }) => {
  const st = d.schedule_status?.state;
  if (!d.schedule?.enabled) return <span className="text-xs text-muted-foreground">Auto off</span>;
  if (st === "active") return <span className="text-xs font-semibold text-ok">Auto ON</span>;
  if (st === "error") return <span className="text-xs font-semibold text-bad">Auto error</span>;
  return <span className="text-xs font-semibold text-late">Auto enabled</span>;
};

const DmaStrip = ({ dmas }) => (
  <div className="mb-8 grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
    {dmas.map((d) => (
      <div key={d.id} className="panel p-4" data-testid={`dma-status-${d.id}`}>
        <div className="flex items-start justify-between gap-2">
          <div className="min-w-0">
            <div className="truncate font-semibold">{d.name}</div>
            <div className="text-xs text-muted-foreground">{tzLabel(d.timezone)} time</div>
          </div>
          <AutoBadge d={d} />
        </div>
        <div className="mt-3 flex items-center gap-2 text-xs text-muted-foreground">
          <CalendarClock className="h-3.5 w-3.5" />
          {d.schedule?.enabled && d.next_runs?.[0]
            ? <>Next prep {fmtTime(d.next_runs[0].run_at, d.timezone)} for {fmtTime(d.next_runs[0].slot, d.timezone)} slot</>
            : "No automatic runs"}
        </div>
      </div>
    ))}
  </div>
);

const AUDIO = {
  ready: ["MP3 ready", "text-ok", Volume2],
  generating: ["MP3 making…", "text-primary", Loader2],
  failed: ["MP3 failed", "text-bad", VolumeX],
  outdated: ["MP3 outdated", "text-warn", AlertTriangle],
};

const AudioBadge = ({ s }) => {
  const [label, cls, Icon] = AUDIO[s.audio_status] || (s.headline ? ["No MP3", "text-muted-foreground", VolumeX] : []);
  if (!label) return null;
  return (
    <span className={`flex items-center gap-1 font-medium ${cls}`} title={s.audio_error || ""} data-testid={`board-audio-${s.id}`}>
      <Icon className={`h-3 w-3 ${s.audio_status === "generating" ? "animate-spin" : ""}`} />{label}
    </span>
  );
};

const ScriptCard = ({ s }) => (
  <Link to={`/scripts/${s.id}`} data-testid={`board-script-${s.id}`}
    className="panel block p-3 transition-colors hover:border-primary/50 hover:bg-elevated">
    <div className="flex flex-wrap items-center gap-2">
      <Tag>{LANG_SHORT[s.language]}</Tag>
      <Tag>{s.duration}s</Tag>
      <Tag>{s.trigger}</Tag>
      <span className="ml-auto"><StatusPill status={s.board_status} /></span>
    </div>
    <div className={`mt-2 line-clamp-2 text-sm ${s.headline ? "" : "text-muted-foreground"}`}>
      {s.headline || s.error || "Generating…"}
    </div>
    <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
      <AudioBadge s={s} />
      <span>by {actorName(s.generated_by)}</span>
      {(s.stale || s.provider_issue) && <span className="flex items-center gap-1 text-warn"><AlertTriangle className="h-3 w-3" />data warning</span>}
    </div>
  </Link>
);

const Slots = ({ scripts }) => {
  const groups = useMemo(() => {
    const m = new Map();
    for (const s of scripts) {
      const key = `${s.dma_id}|${s.broadcast_time}`;
      if (!m.has(key)) m.set(key, { dma: s.dma_name, tz: s.timezone, time: s.broadcast_time, items: [] });
      m.get(key).items.push(s);
    }
    return [...m.values()].sort((a, b) => new Date(b.time) - new Date(a.time));
  }, [scripts]);
  if (!groups.length) {
    return (
      <div className="panel flex flex-col items-center gap-3 p-12 text-center" data-testid="board-empty">
        <Mic className="h-8 w-8 text-muted-foreground" />
        <div className="font-semibold">No scripts for the last 12 hours</div>
        <Link to="/generate"><Button data-testid="board-empty-generate-btn">Generate a script now</Button></Link>
      </div>
    );
  }
  return (
    <div className="space-y-4">
      {groups.map((g) => (
        <section key={`${g.dma}-${g.time}`} className="grid gap-3 md:grid-cols-[220px_1fr]" data-testid="board-slot">
          <div className="md:pt-2">
            <div className="tabular text-lg font-semibold">{fmtTime(g.time, g.tz)}</div>
            <div className="text-xs text-muted-foreground">{fmtDay(g.time, g.tz)} · {g.dma}</div>
            {g.tz !== userTz && <div className="text-xs text-muted-foreground">Your time {fmtTime(g.time, userTz)}</div>}
          </div>
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">{g.items.map((s) => <ScriptCard key={s.id} s={s} />)}</div>
        </section>
      ))}
    </div>
  );
};

export default function Dashboard() {
  const api = useApi();
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const load = useCallback(async () => {
    try {
      setData((await api.get("/dashboard")).data);
      setError(null);
    } catch (e) {
      setError(errMsg(e));
    }
  }, [api]);
  useEffect(() => {
    load();
    const t = setInterval(load, 20000);
    return () => clearInterval(t);
  }, [load]);

  return (
    <div className="fade-in" data-testid="dashboard-page">
      <div className="mb-6 flex items-end justify-between gap-4">
        <div>
          <div className="eyebrow">Broadcast board</div>
          <h1 className="text-2xl font-semibold">Scripts by market & slot</h1>
        </div>
        <Button variant="outline" size="sm" onClick={load} data-testid="board-refresh-btn"><RefreshCw className="mr-2 h-4 w-4" />Refresh</Button>
      </div>
      <SetupBanner />
      {error && <div className="mb-4 text-sm text-bad" data-testid="board-error">{error}</div>}
      {data && (
        <>
          <div className="mb-6 grid grid-cols-2 gap-3 lg:grid-cols-5">
            {METRICS.map(([k, label, cls]) => (
              <div key={k} className="panel p-4" data-testid={`metric-${k}`}>
                <div className="eyebrow">{label}</div>
                <div className={`tabular mt-1 text-3xl font-semibold ${cls}`}>{data.counts[k]}</div>
              </div>
            ))}
          </div>
          <div className="eyebrow mb-2">Markets & automatic scheduling</div>
          <DmaStrip dmas={data.dmas} />
          <div className="eyebrow mb-2">Slots (last 12 hours and upcoming)</div>
          <Slots scripts={data.scripts} />
        </>
      )}
    </div>
  );
}
