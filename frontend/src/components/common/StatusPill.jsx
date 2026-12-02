const MAP = {
  ready: ["Approved · Ready", "text-ok bg-ok/10 border-ok/30"],
  approved: ["Approved · Ready", "text-ok bg-ok/10 border-ok/30"],
  pending: ["Ready", "text-ok bg-ok/10 border-ok/30"],
  ready_for_review: ["Ready", "text-ok bg-ok/10 border-ok/30"],
  generating: ["Generating", "text-cyan bg-cyan/10 border-cyan/30"],
  delayed: ["Delayed", "text-late bg-late/10 border-late/40"],
  failed: ["Failed", "text-bad bg-bad/10 border-bad/40"],
  partial: ["Partial", "text-late bg-late/10 border-late/40"],
  read: ["Read on air", "text-cyan bg-cyan/10 border-cyan/30"],
  superseded: ["Superseded", "text-muted-foreground bg-muted border-border"],
  succeeded: ["Succeeded", "text-ok bg-ok/10 border-ok/30"],
  running: ["Running", "text-cyan bg-cyan/10 border-cyan/30"],
  queued: ["Queued", "text-muted-foreground bg-muted border-border"],
  skipped: ["Skipped", "text-muted-foreground bg-muted border-border"],
};

export const StatusPill = ({ status, testId }) => {
  const [label, cls] = MAP[status] || [status, "text-muted-foreground bg-muted border-border"];
  return (
    <span data-testid={testId} className={`inline-flex items-center gap-1.5 rounded border px-2 py-0.5 text-[11px] font-semibold uppercase tracking-wide whitespace-nowrap ${cls}`}>
      {(status === "generating" || status === "running") && <span className="on-air-dot h-1.5 w-1.5 rounded-full bg-current" />}
      {label}
    </span>
  );
};

export const Tag = ({ children, className = "" }) => (
  <span className={`inline-flex items-center rounded border border-border bg-elevated px-1.5 py-0.5 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground ${className}`}>
    {children}
  </span>
);
