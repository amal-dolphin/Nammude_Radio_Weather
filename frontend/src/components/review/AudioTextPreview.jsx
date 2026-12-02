import { useEffect, useState } from "react";
import { AlertTriangle } from "lucide-react";
import { useApi, errMsg } from "@/lib/api";

const ROLE = { host: "Host", rj: "RJ" };

export default function AudioTextPreview({ scriptId, format, version, suffix }) {
  const api = useApi();
  const [open, setOpen] = useState(false);
  const [data, setData] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!open) { return; }
    setError("");
    api.get(`/scripts/${scriptId}/audio-text`, { params: { format } })
      .then((r) => setData(r.data))
      .catch((e) => setError(errMsg(e)));
  }, [open, scriptId, format, version]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className="mt-3" data-testid={`audio-text-preview${suffix}`}>
      <button type="button" className="text-xs underline text-muted-foreground hover:text-foreground"
        onClick={() => setOpen(!open)} data-testid={`audio-text-toggle${suffix}`}>
        {open ? "Hide" : "Preview"} what the voice will say
      </button>
      {open && error && <div className="mt-2 text-xs text-bad">{error}</div>}
      {open && data && (
        <div className="mt-2 space-y-2">
          {data.warnings.length > 0 && (
            <div className="rounded border border-warn/40 bg-warn/10 p-2 text-xs" data-testid={`audio-text-warnings${suffix}`}>
              <div className="mb-1 flex items-center gap-1 font-medium"><AlertTriangle className="h-3.5 w-3.5" />Check before generating</div>
              <ul className="list-disc pl-4">{data.warnings.map((w, i) => <li key={`${w.token}-${i}`}>{w.message}</li>)}</ul>
            </div>
          )}
          {data.segments.map((s, i) => (
            <div key={i} className="rounded border border-border p-2 text-xs" data-testid={`audio-text-segment-${i}${suffix}`}>
              <div className="eyebrow mb-1">{ROLE[s.role]} · spoken text</div>
              <div className="whitespace-pre-wrap leading-relaxed">{s.spoken}</div>
            </div>
          ))}
          <div className="text-xs text-muted-foreground">Edit the script or the market's pronunciation guide to change this. The written script stays as you wrote it.</div>
        </div>
      )}
    </div>
  );
}
