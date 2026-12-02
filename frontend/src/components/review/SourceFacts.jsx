import { useEffect, useMemo, useState } from "react";
import { Loader2, Wand2 } from "lucide-react";
import { fmt, ago } from "@/lib/time";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";

const KIND = {
  traffic_incident: "Incident", traffic_flow: "Flow", weather_alert: "Alert",
  weather_observation: "Now", weather_forecast: "Hourly", weather_outlook: "Outlook", local_news: "News", local_event: "Event",
};

const ProviderLine = ({ p }) => (
  <div className="flex items-center justify-between gap-2 text-xs">
    <span className="truncate">{p.provider}</span>
    <span className={!p.ok ? "text-bad" : p.stale ? "text-warn" : "text-ok"}>
      {!p.ok ? "unavailable" : p.stale ? "stale" : "ok"} · {ago(p.retrieved_at)}
    </span>
  </div>
);

const sameSet = (a, b) => a.size === b.size && [...a].every((x) => b.has(x));

export default function SourceFacts({ s, onRewrite, busy }) {
  const used = useMemo(() => new Set(s.included_fact_ids || []), [s.included_fact_ids]);
  const [picked, setPicked] = useState(used);
  useEffect(() => { setPicked(new Set(s.included_fact_ids || [])); }, [s.id, s.included_fact_ids]);
  const ps = s.provider_status || {};
  const canRewrite = onRewrite && ["ready_for_review", "approved", "failed"].includes(s.status) && (s.facts || []).length > 0;
  const changed = !sameSet(picked, used);
  const toggle = (fid) => setPicked((p) => { const n = new Set(p); n.has(fid) ? n.delete(fid) : n.add(fid); return n; });

  return (
    <div className="panel p-4" data-testid="source-facts">
      <div className="mb-1 flex items-center justify-between">
        <div className="eyebrow">Source facts</div>
        {canRewrite && <span className="text-xs text-muted-foreground" data-testid="facts-selected-count">{picked.size} selected</span>}
      </div>
      {canRewrite && <div className="mb-3 text-xs text-muted-foreground">Tick what the script should mention, then rewrite.</div>}
      <div className="mb-4 space-y-1.5 rounded border border-border bg-background p-3">
        {["traffic", "weather", "news"].map((k) => ps[k] && <ProviderLine key={k} p={ps[k]} />)}
        {!ps.traffic && <div className="text-xs text-muted-foreground">No provider data yet.</div>}
      </div>
      {!s.facts?.length && <div className="text-sm text-muted-foreground">No facts were returned by the providers.</div>}
      <ul className="space-y-2">
        {(s.facts || []).map((f) => {
          const on = picked.has(f.id);
          return (
            <li key={f.id} data-testid={`fact-${f.id}`} onClick={() => canRewrite && toggle(f.id)}
              className={`rounded border p-2.5 text-sm transition-colors ${canRewrite ? "cursor-pointer" : ""} ${on ? "border-primary/40 bg-primary/5" : "border-border opacity-75 hover:opacity-100"}`}>
              <div className="mb-1 flex items-center gap-2 text-[11px] uppercase tracking-wide text-muted-foreground">
                {canRewrite && <Checkbox checked={on} onClick={(e) => e.stopPropagation()} onCheckedChange={() => toggle(f.id)} data-testid={`fact-checkbox-${f.id}`} />}
                <span className="font-mono-ui">{f.id}</span><span>{KIND[f.kind] || f.kind}</span>
                {f.priority === 1 && <span className="rounded bg-bad/15 px-1 text-bad" data-testid={`fact-urgent-${f.id}`}>Urgent</span>}
                <span className="truncate">{f.area}</span>
                {used.has(f.id) && <span className="ml-auto normal-case tracking-normal text-primary">in script</span>}
              </div>
              <div>{f.text}</div>
              {f.rank_reason && <div className="mt-1 text-xs text-muted-foreground" data-testid={`fact-reason-${f.id}`}>#{f.rank} · {f.rank_reason}</div>}
              {f.data?.link && <a href={f.data.link} target="_blank" rel="noreferrer" onClick={(e) => e.stopPropagation()}
                className="mt-1 inline-block text-xs text-primary underline" data-testid={`fact-link-${f.id}`}>Open story ({f.data.source || "source"})</a>}
              <div className="mt-1 text-[11px] text-muted-foreground">
                {f.provider} · source {f.source_time ? fmt(f.source_time) : "n/a"} · retrieved {ago(f.retrieved_at)}
              </div>
            </li>
          );
        })}
      </ul>
      {canRewrite && changed && (
        <div className="sticky bottom-20 mt-3 flex items-center gap-2 rounded-md border border-primary/40 bg-card p-2 shadow-lg lg:bottom-4" data-testid="rewrite-bar">
          <Button className="flex-1" disabled={busy || picked.size === 0} onClick={() => onRewrite([...picked])} data-testid="rewrite-selected-btn">
            {busy ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : <Wand2 className="mr-2 h-4 w-4" />}Rewrite with {picked.size} selected
          </Button>
          <Button variant="ghost" onClick={() => setPicked(new Set(used))} data-testid="rewrite-reset-btn">Reset</Button>
        </div>
      )}
    </div>
  );
}
