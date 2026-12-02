import { useEffect, useState } from "react";
import { toast } from "sonner";
import { CalendarClock } from "lucide-react";
import { useApi, errMsg } from "@/lib/api";
import { DAYS } from "@/lib/time";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";

const hourLabel = (h) => `${((h + 11) % 12) + 1} ${h < 12 ? "AM" : "PM"}`;
const LENGTHS = [[60, "60 seconds"], [90, "90 seconds"], [120, "2 minutes"], [150, "2½ minutes"]];

const Toggle = ({ on, onClick, children, testId }) => (
  <button type="button" onClick={onClick} data-testid={testId}
    className={`rounded-md border px-2.5 py-1.5 text-xs transition-colors ${on ? "border-primary bg-primary/15 text-primary" : "border-border text-muted-foreground hover:bg-accent"}`}>
    {children}
  </button>
);

export default function ScheduleEditor({ dma, duration, onSaved }) {
  const api = useApi();
  const [sch, setSch] = useState(dma.schedule);
  const [busy, setBusy] = useState(false);
  useEffect(() => { setSch(dma.schedule); }, [dma]);
  const flip = (k, v) => setSch({ ...sch, [k]: sch[k].includes(v) ? sch[k].filter((x) => x !== v) : [...sch[k], v].sort((a, b) => a - b) });

  const save = async (override = {}) => {
    const next = { ...sch, ...override };
    if (!next.days.length || !next.hours.length) return toast.error("Pick at least one day and one broadcast time.");
    setBusy(true);
    try {
      const d = (await api.put(`/dmas/${dma.id}/schedule`, { ...next, lead_minutes: 15, duration })).data;
      toast.success(next.enabled ? `Schedule saved. ${d.next_update}` : "Automatic updates are off. Generate Now still works.");
      onSaved();
    } catch (e) { toast.error(`Schedule not saved: ${errMsg(e)}`); }
    setBusy(false);
  };

  return (
    <div className="panel space-y-5 p-5" data-testid="schedule-editor">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="eyebrow">Automatic updates</div>
          <div className="text-lg font-semibold">Write updates on a schedule</div>
          <div className="mt-1 flex items-center gap-1.5 text-sm text-muted-foreground" data-testid="schedule-next-update">
            <CalendarClock className="h-4 w-4" />{dma.next_update}
          </div>
        </div>
        <label className="flex items-center gap-3 text-sm">
          <Switch checked={sch.enabled} onCheckedChange={(v) => save({ enabled: v })} disabled={busy} data-testid="schedule-enabled-switch" />
          {sch.enabled ? "On" : "Off"}
        </label>
      </div>
      <div>
        <div className="eyebrow mb-2">Broadcast days</div>
        <div className="flex flex-wrap gap-1.5">{DAYS.map((d, i) => <Toggle key={d} on={sch.days.includes(i)} onClick={() => flip("days", i)} testId={`schedule-day-${i}`}>{d}</Toggle>)}</div>
      </div>
      <div>
        <div className="eyebrow mb-2">Broadcast times ({dma.timezone_label} time)</div>
        <div className="grid grid-cols-4 gap-1.5 sm:grid-cols-8">
          {Array.from({ length: 24 }, (_, h) => <Toggle key={h} on={sch.hours.includes(h)} onClick={() => flip("hours", h)} testId={`schedule-hour-${h}`}>{hourLabel(h)}</Toggle>)}
        </div>
        <div className="mt-2 text-xs text-muted-foreground">Each update is written 15 minutes before its broadcast time, ready for review.</div>
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <span className="text-xs text-muted-foreground" data-testid="schedule-length-note">Length: {LENGTHS.find(([n]) => n === duration)?.[1]} (from Default update length above)</span>
        <Button onClick={() => save()} disabled={busy} data-testid="save-schedule-btn">Save schedule</Button>
      </div>
    </div>
  );
}
