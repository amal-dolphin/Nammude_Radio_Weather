import { useEffect, useRef, useState } from "react";
import { Loader2, MapPin } from "lucide-react";
import { useApi } from "@/lib/api";
import { Input } from "@/components/ui/input";

const KIND_LABEL = { city: "City", neighborhood: "Neighborhood", county: "County" };

export default function PlaceSearch({ value, onText, onPick, near, testId }) {
  const api = useApi();
  const [items, setItems] = useState([]);
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const typed = useRef(false);

  useEffect(() => {
    if (!typed.current || (value || "").trim().length < 2) { setItems([]); return; }
    const t = setTimeout(async () => {
      setLoading(true);
      try {
        const params = { q: value.replace(/\s+area$/i, "") };
        if (near) { params.lat = near.lat; params.lng = near.lng; }
        setItems((await api.get("/places/suggest", { params })).data);
        setOpen(true);
      } catch { setItems([]); }
      setLoading(false);
    }, 300);
    return () => clearTimeout(t);
  }, [value, near, api]);

  return (
    <div className="relative">
      <MapPin className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
      <Input value={value} className="pl-9" placeholder="Start typing a city, neighborhood or county…" data-testid={testId}
        onChange={(e) => { typed.current = true; onText(e.target.value); }}
        onFocus={() => items.length && setOpen(true)} onBlur={() => setTimeout(() => setOpen(false), 150)} />
      {loading && <Loader2 className="absolute right-3 top-1/2 h-4 w-4 -translate-y-1/2 animate-spin text-muted-foreground" />}
      {open && items.length > 0 && (
        <ul className="absolute z-40 mt-1 max-h-72 w-full overflow-auto rounded-md border border-border bg-popover py-1 shadow-lg" data-testid={`${testId}-suggestions`}>
          {items.map((p, i) => (
            <li key={`${p.title}-${i}`}>
              <button type="button" onMouseDown={(e) => e.preventDefault()} data-testid={`${testId}-suggestion-${i}`}
                onClick={() => { typed.current = false; setOpen(false); onPick(p); }}
                className="flex w-full items-center justify-between gap-3 px-3 py-2 text-left text-sm hover:bg-accent">
                <span className="min-w-0 truncate">{p.title}</span>
                <span className="shrink-0 text-xs text-muted-foreground">{KIND_LABEL[p.kind]}{near ? ` · ${Math.round(p.distance_km * 0.621)} mi away` : ""}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
