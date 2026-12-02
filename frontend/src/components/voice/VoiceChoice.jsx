import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { Loader2, Play, Square } from "lucide-react";
import { useApi, errMsg } from "@/lib/api";

let optionsPromise = null;
const loadOptions = (api) => {
  if (!optionsPromise) optionsPromise = api.get("/audio/voice-options").then((r) => r.data).catch(() => { optionsPromise = null; return { configured: false, languages: {} }; });
  return optionsPromise;
};
const sampleCache = {};

export const useVoiceOptions = (language) => {
  const api = useApi();
  const [opts, setOpts] = useState(null);
  useEffect(() => { loadOptions(api).then(setOpts); }, [api]);
  return opts ? { configured: opts.configured, voices: opts.languages[language] || [] } : null;
};

const SampleButton = ({ language, gender, testId }) => {
  const api = useApi();
  const [state, setState] = useState("idle");
  const audio = useRef(null);
  useEffect(() => () => { audio.current?.pause(); }, []);
  const play = async (e) => {
    e.stopPropagation();
    if (state === "playing") { audio.current?.pause(); setState("idle"); return; }
    const key = `${language}:${gender}`;
    try {
      if (!sampleCache[key]) {
        setState("loading");
        const r = await api.get("/audio/sample", { params: { language, gender }, responseType: "blob" });
        sampleCache[key] = URL.createObjectURL(r.data);
      }
      audio.current = new Audio(sampleCache[key]);
      audio.current.onended = () => setState("idle");
      await audio.current.play();
      setState("playing");
    } catch (err) {
      setState("idle");
      toast.error(err?.response?.data instanceof Blob ? "The voice sample could not be played right now." : errMsg(err));
    }
  };
  return (
    <span role="button" tabIndex={0} onClick={play} onKeyDown={(e) => e.key === "Enter" && play(e)} data-testid={testId}
      className="inline-flex items-center gap-1 rounded-full border border-border px-2 py-0.5 text-[11px] text-muted-foreground transition-colors hover:border-primary hover:text-primary">
      {state === "loading" ? <Loader2 className="h-3 w-3 animate-spin" /> : state === "playing" ? <Square className="h-3 w-3" /> : <Play className="h-3 w-3" />}
      {state === "playing" ? "Stop" : "Sample"}
    </span>
  );
};

export default function VoiceChoice({ language, value, onChange, testPrefix = "voice" }) {
  const opts = useVoiceOptions(language);
  if (!opts) return <div className="text-xs text-muted-foreground">Loading voices…</div>;
  if (!opts.configured || !opts.voices.length) return <div className="text-xs text-muted-foreground" data-testid={`${testPrefix}-none`}>No voices are available for this language yet.</div>;
  return (
    <div className="flex flex-wrap gap-2" data-testid={`${testPrefix}-choice`}>
      {opts.voices.map((v) => (
        <button key={v.gender} type="button" onClick={() => onChange(v.gender)} data-testid={`${testPrefix}-${v.gender}`}
          className={`flex items-center gap-3 rounded-md border px-4 py-2 text-left text-sm transition-colors ${value === v.gender ? "border-primary bg-primary/15" : "border-border hover:bg-accent"}`}>
          <span>
            <span className={`block font-medium ${value === v.gender ? "text-primary" : ""}`}>{v.label}</span>
            {v.name && <span className="block text-[11px] text-muted-foreground">{v.name}</span>}
          </span>
          <SampleButton language={language} gender={v.gender} testId={`${testPrefix}-sample-${v.gender}`} />
        </button>
      ))}
    </div>
  );
}
