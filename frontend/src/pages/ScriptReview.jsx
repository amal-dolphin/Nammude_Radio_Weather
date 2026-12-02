import { useCallback, useEffect, useRef, useState } from "react";
import { useParams, useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { AlertTriangle, RefreshCw, Save, Copy, FileDown } from "lucide-react";
import Section from "@/components/common/Section";
import { useApi, errMsg } from "@/lib/api";
import { fmt, fmtTime, userTz, LANG, wordCount, WPS, actorName, ago } from "@/lib/time";
import { StatusPill, Tag } from "@/components/common/StatusPill";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import SourceFacts from "@/components/review/SourceFacts";
import AudioPanel from "@/components/review/AudioPanel";

const Warnings = ({ s }) => {
  const ps = s.provider_status || {};
  const items = [];
  for (const k of ["traffic", "weather"]) {
    const p = ps[k];
    if (!p) continue;
    if (!p.ok) items.push(`${p.provider} unavailable: ${p.error}`);
    else if (p.error) items.push(`${p.provider} partially failed: ${p.error}`);
    if (p.stale) items.push(`${p.provider} data may be stale.`);
    (p.alert_errors || []).forEach((e) => items.push(e));
  }
  if (s.error) items.unshift(s.error);
  if (!items.length) return null;
  return (
    <div className="stripe-warn mb-4 space-y-1 rounded-md border border-warn/40 p-3 text-sm" data-testid="provider-warnings">
      {items.map((t, i) => <div key={i} className="flex gap-2"><AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warn" />{t}</div>)}
    </div>
  );
};

const Meta = ({ s }) => (
  <div className="mb-4 flex flex-wrap items-center gap-2 text-sm">
    <StatusPill status={s.status} testId="script-status" />
    <Tag>{LANG[s.language]}</Tag><Tag>{s.duration}s</Tag><Tag>{s.trigger}</Tag>
    <span className="text-muted-foreground">Slot {fmtTime(s.broadcast_time, s.timezone)}{s.timezone !== userTz && ` · your time ${fmtTime(s.broadcast_time)}`}</span>
  </div>
);

const Editor = ({ s, text, setText, size }) => {
  const words = wordCount(text);
  const est = (words / WPS[s.language]).toFixed(1);
  const over = est > s.duration * 1.15;
  const editable = ["ready_for_review", "approved"].includes(s.status);
  return (
    <div>
      <Textarea value={text} onChange={(e) => setText(e.target.value)} disabled={!editable} data-testid="script-editor"
        className={`min-h-[320px] resize-y bg-background leading-relaxed ${s.language === "ml" ? "font-ml" : ""}`} style={{ fontSize: size }} />
      <div className="mt-2 flex flex-wrap items-center gap-3 text-xs text-muted-foreground tabular" data-testid="word-meter">
        <span>{words} words</span>
        <span className={over ? "text-late" : ""}>est. {est}s of {s.duration}s</span>
        {s.edited_by && <span>edited by {actorName(s.edited_by)} {ago(s.edited_at)}</span>}
      </div>
    </div>
  );
};

const Activity = ({ s }) => (
  <div className="panel p-4" data-testid="script-activity">
    <div className="eyebrow mb-3">Accountability</div>
    <dl className="grid grid-cols-[110px_1fr] gap-y-1.5 text-sm">
      <dt className="text-muted-foreground">Generated</dt><dd>{actorName(s.generated_by)} · {fmt(s.generated_at || s.created_at)}</dd>
      <dt className="text-muted-foreground">Edited</dt><dd>{s.edited_by ? `${actorName(s.edited_by)} · ${fmt(s.edited_at)}` : "—"}</dd>
      <dt className="text-muted-foreground">Model</dt><dd className="font-mono-ui text-xs">{s.model || "—"}</dd>
    </dl>
    {s.history?.length > 0 && (
      <ul className="mt-3 space-y-1 border-t border-border pt-3 text-xs text-muted-foreground">
        {s.history.slice(0, 12).map((h) => <li key={h.id}>{fmt(h.ts)} · {h.action} · {actorName(h.actor)}</li>)}
      </ul>
    )}
  </div>
);

export default function ScriptReview() {
  const { id } = useParams();
  const api = useApi();
  const navigate = useNavigate();
  const [s, setS] = useState(null);
  const [text, setText] = useState("");
  const [size, setSize] = useState(18);
  const [busy, setBusy] = useState(false);

  const retry = useRef({ timer: null, tries: 0 });
  const load = useCallback(async () => {
    try {
      const d = (await api.get(`/scripts/${id}`)).data;
      if (d.id !== id) return;
      retry.current.tries = 0;
      setS(d);
      setText((t) => (t && d.status !== "generating" ? t : d.edited_text || d.original_text || ""));
      return d;
    } catch (e) {
      if (retry.current.tries === 0) toast.error(errMsg(e));
      if (retry.current.tries < 3) {
        retry.current.tries += 1;
        retry.current.timer = setTimeout(load, 5000);
      }
    }
  }, [api, id]);

  useEffect(() => {
    setText(""); load();
    const r = retry.current;
    return () => { clearTimeout(r.timer); r.tries = 0; };
  }, [id]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!s || (s.status !== "generating" && s.audio?.status !== "generating")) return;
    const t = setTimeout(load, 2000);
    return () => clearTimeout(t);
  }, [s, load]);

  const act = async (path, body, msg) => {
    setBusy(true);
    try {
      const r = await api[body ? "patch" : "post"](`/scripts/${id}${path}`, body);
      if (r.data?.id && r.data.id !== id && r.data.type) {
        toast.success("Regenerating with fresh data…");
        return pollJob(r.data.id);
      }
      setS(r.data);
      setText(r.data.edited_text || r.data.original_text || "");
      toast.success(msg);
    } catch (e) { toast.error(errMsg(e)); }
    setBusy(false);
  };

  const pollJob = async (jobId) => {
    try {
      const j = (await api.get(`/jobs/${jobId}`)).data;
      if (["succeeded", "failed", "partial"].includes(j.status)) {
        setBusy(false);
        if (j.status === "failed") toast.error(j.errors?.[0] || "Generation failed");
        if (j.script_ids?.[0]) navigate(`/scripts/${j.script_ids[0]}`);
      } else setTimeout(() => pollJob(jobId), 1500);
    } catch (e) { setBusy(false); toast.error(errMsg(e)); }
  };

  const rewrite = async (factIds) => {
    setBusy(true);
    try {
      const r = await api.post(`/scripts/${id}/rewrite`, { fact_ids: factIds });
      toast.success(`Rewriting with ${factIds.length} selected fact(s)…`);
      pollJob(r.data.id);
    } catch (e) { toast.error(errMsg(e)); setBusy(false); }
  };

  const downloadPdf = async () => {
    try {
      const r = await api.get(`/scripts/${id}/pdf`, { responseType: "blob" });
      const name = (r.headers["content-disposition"] || "").match(/filename="(.+)"/)?.[1] || `script-${id}.pdf`;
      const url = URL.createObjectURL(r.data);
      const a = document.createElement("a");
      a.href = url; a.download = name; a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (e) { toast.error("Could not create the PDF"); }
  };

  if (!s) return <div className="text-muted-foreground">Loading script…</div>;
  const dirty = text.trim() !== (s.edited_text || s.original_text || "").trim();
  const actions = (
    <div className="flex flex-wrap gap-2" data-testid="review-actions">
      <Button variant="outline" disabled={!dirty || busy} onClick={() => act("", { edited_text: text }, "Edit saved")} data-testid="save-edit-btn"><Save className="mr-2 h-4 w-4" />Save edit</Button>
      <Button variant="outline" disabled={busy || ["generating", "read", "superseded"].includes(s.status)} onClick={() => act("/regenerate", null)} data-testid="regenerate-btn"><RefreshCw className="mr-2 h-4 w-4" />Regenerate</Button>
      <Button variant="outline" disabled={!(s.edited_text || s.original_text)} onClick={downloadPdf} data-testid="download-pdf-btn"
        title={dirty ? "Save your edit first — the PDF uses the saved text" : ""}><FileDown className="mr-2 h-4 w-4" />Download PDF</Button>
      <Button variant="ghost" onClick={() => { navigator.clipboard.writeText(text); toast.success("Copied"); }} data-testid="copy-btn"><Copy className="h-4 w-4" /></Button>
    </div>
  );

  return (
    <div className="fade-in" data-testid="script-review-page">
      <div className="eyebrow">{s.dma_name} · {s.coverage_area_names?.join(", ")}</div>
      <h1 className="mb-3 text-2xl font-semibold" data-testid="script-headline">{s.headline || (s.status === "generating" ? "Generating…" : "No script")}</h1>
      <Meta s={s} />
      {s.options && (
        <div className="mb-3 text-xs text-muted-foreground" data-testid="script-options">
          Incoming host: {s.options.incoming_host || "none"} · Source attribution {s.options.attribution ? "on" : "off"}
        </div>
      )}
      <Warnings s={s} />
      <Tabs defaultValue="copy" className="lg:hidden">
        <TabsList className="mb-3 w-full"><TabsTrigger value="copy" className="flex-1">Spoken copy</TabsTrigger><TabsTrigger value="facts" className="flex-1">Sources</TabsTrigger></TabsList>
        <TabsContent value="copy" className="space-y-4"><Editor s={s} text={text} setText={setText} size={size} />{actions}</TabsContent>
        <TabsContent value="facts"><SourceFacts s={s} onRewrite={rewrite} busy={busy} /></TabsContent>
      </Tabs>
      <div className="hidden gap-6 lg:grid lg:grid-cols-[1.6fr_1fr]">
        <div className="space-y-4">
          <div className="flex items-center gap-2">
            <span className="eyebrow">Text size</span>
            {[16, 18, 22, 26].map((n) => <button key={n} onClick={() => setSize(n)} data-testid={`font-size-${n}`}
              className={`rounded border px-2 py-0.5 text-xs ${size === n ? "border-primary text-primary" : "border-border text-muted-foreground"}`}>{n}</button>)}
          </div>
          <Editor s={s} text={text} setText={setText} size={size} />
          {actions}
          <AudioPanel key={s.id} s={s} onChange={load} dirty={dirty} />
          {s.producer_notes?.length > 0 && (
            <Section title="Producer notes" hint={`${s.producer_notes.length} note(s) about what was left out`} testId="producer-notes">
              <ul className="list-disc space-y-1 pl-5 text-sm text-muted-foreground">{s.producer_notes.map((n, i) => <li key={i}>{n}</li>)}</ul>
            </Section>
          )}
        </div>
        <div className="space-y-4"><SourceFacts s={s} onRewrite={rewrite} busy={busy} /><Activity s={s} /></div>
      </div>
      <div className="mt-4 space-y-4 lg:hidden">
        <AudioPanel key={s.id} s={s} onChange={load} dirty={dirty} mobile />
        {s.producer_notes?.length > 0 && (
          <Section title="Producer notes" testId="producer-notes-mobile">
            <ul className="list-disc space-y-1 pl-5 text-sm text-muted-foreground">{s.producer_notes.map((n, i) => <li key={i}>{n}</li>)}</ul>
          </Section>
        )}
        <Activity s={s} />
      </div>
    </div>
  );
}
