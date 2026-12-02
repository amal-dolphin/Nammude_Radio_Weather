import { useState } from "react";
import { X } from "lucide-react";

export default function ChipInput({ value, onChange, placeholder, testId }) {
  const [draft, setDraft] = useState("");
  const add = (raw) => {
    const items = raw.split(",").map((x) => x.trim()).filter(Boolean);
    const have = new Set(value.map((v) => v.toLowerCase()));
    const fresh = items.filter((i) => !have.has(i.toLowerCase()));
    if (fresh.length) onChange([...value, ...fresh]);
    setDraft("");
  };
  const onKey = (e) => {
    if (e.key === "Enter" || e.key === ",") { e.preventDefault(); add(draft); }
    if (e.key === "Backspace" && !draft && value.length) onChange(value.slice(0, -1));
  };
  return (
    <div className="flex min-h-[40px] flex-wrap items-center gap-1.5 rounded-md border border-input bg-background px-2 py-1.5" data-testid={testId}>
      {value.map((v) => (
        <span key={v} className="inline-flex items-center gap-1 rounded border border-border bg-elevated px-2 py-0.5 text-xs">
          {v}
          <button type="button" onClick={() => onChange(value.filter((x) => x !== v))} aria-label={`Remove ${v}`}
            className="text-muted-foreground hover:text-bad" data-testid={`${testId}-remove-${v}`}><X className="h-3 w-3" /></button>
        </span>
      ))}
      <input value={draft} onChange={(e) => setDraft(e.target.value)} onKeyDown={onKey} onBlur={() => draft && add(draft)}
        placeholder={value.length ? "Add more…" : placeholder} data-testid={`${testId}-input`}
        className="min-w-[120px] flex-1 bg-transparent px-1 py-0.5 text-sm outline-none placeholder:text-muted-foreground" />
    </div>
  );
}
