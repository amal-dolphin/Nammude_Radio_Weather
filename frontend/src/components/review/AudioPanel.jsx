import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Download, Loader2, Volume2 } from "lucide-react";
import { useApi, errMsg } from "@/lib/api";
import { useMe } from "@/context/MeContext";
import { Button } from "@/components/ui/button";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import AudioTextPreview from "@/components/review/AudioTextPreview";

const Choice = ({ label, value, onChange, options, testId }) => (
  <div className="flex flex-wrap items-center gap-2">
    <span className="text-xs text-muted-foreground w-20">{label}</span>
    <ToggleGroup type="single" variant="outline" size="sm" value={value} onValueChange={(v) => v && onChange(v)} data-testid={testId}>
      {options.map(([v, text]) => <ToggleGroupItem key={v} value={v} className="data-[state=on]:bg-primary data-[state=on]:text-primary-foreground data-[state=on]:border-primary" data-testid={`${testId}-${v}`}>{text}</ToggleGroupItem>)}
    </ToggleGroup>
  </div>
);

const READERS = [["male", "Male"], ["female", "Female"]];
const FORMATS = [["duo", "Host intro + RJ"], ["solo", "RJ only"]];

export default function AudioPanel({ s, onChange, dirty, mobile }) {
  const api = useApi();
  const { config } = useMe();
  const [url, setUrl] = useState(null);
  const [reader, setReader] = useState(s.audio?.reader || s.options?.voice || "female");
  const [format, setFormat] = useState(s.audio?.format || "solo");
  useEffect(() => {
    if (s.audio?.reader) setReader(s.audio.reader);
    if (s.audio?.format) setFormat(s.audio.format);
  }, [s.audio?.reader, s.audio?.format]);
  const a = s.audio;
  const suffix = mobile ? "-mobile" : "";
  const host = reader === "male" ? "female" : "male";
  const approved = ["ready_for_review", "approved", "read"].includes(s.status);

  const request = async () => {
    try {
      await api.post(`/scripts/${s.id}/audio`, { reader, format });
      setUrl(null);
      onChange();
    } catch (e) { toast.error(errMsg(e)); }
  };
  const play = async () => {
    try { setUrl((await api.get(`/scripts/${s.id}/audio-url`)).data.url); } catch (e) { toast.error(errMsg(e)); }
  };

  const download = async () => {
    try {
      const { url, filename } = (await api.get(`/scripts/${s.id}/audio-url`, { params: { download: true } })).data;
      const link = document.createElement("a");
      link.href = url;
      link.download = filename || "script.mp3";
      document.body.appendChild(link);
      link.click();
      link.remove();
    } catch (e) { toast.error(errMsg(e)); }
  };

  if (!config?.audio_enabled) {
    return (
      <div className="panel p-4 text-sm text-muted-foreground" data-testid={`audio-disabled${suffix}`}>
        <div className="eyebrow mb-1">Audio preview (optional)</div>
        Off. Add an ElevenLabs key to turn on audio previews.
      </div>
    );
  }
  return (
    <div className="panel p-4" data-testid={`audio-panel${suffix}`}>
      <div className="eyebrow mb-2">Audio preview · ElevenLabs</div>
      <div className="mb-3 space-y-2">
        <Choice label="RJ voice" value={reader} onChange={setReader} options={READERS} testId={`audio-reader${suffix}`} />
        <Choice label="Format" value={format} onChange={setFormat} options={FORMATS} testId={`audio-format${suffix}`} />
        {format === "duo" && <div className="text-xs text-muted-foreground" data-testid={`audio-format-hint${suffix}`}>A {host} host opens and closes; the {reader} RJ reads the script.</div>}
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <Button variant="outline" disabled={dirty || a?.status === "generating" || !approved}
          onClick={request} data-testid={`generate-audio-btn${suffix}`}>
          {a?.status === "generating" ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : <Volume2 className="mr-2 h-4 w-4" />}
          {a?.status === "ready" ? "Re-generate audio" : "Generate audio preview"}
        </Button>
        {a?.status === "ready" && <Button variant="ghost" onClick={play} data-testid={`play-audio-btn${suffix}`}>Load player</Button>}
        {a?.status === "ready" && <Button variant="outline" onClick={download} data-testid={`download-audio-btn${suffix}`}><Download className="mr-2 h-4 w-4" />Download MP3</Button>}
        {a && <span className="text-xs text-muted-foreground" data-testid={`audio-status${suffix}`}>Last clip: {a.status}{a.reader ? ` · ${a.reader} RJ${a.format === "duo" ? " + host" : ""}` : ""}</span>}
      </div>
      {dirty && <div className="mt-2 text-xs text-muted-foreground">Save your edit before generating audio.</div>}
      {!dirty && <AudioTextPreview scriptId={s.id} format={format} version={`${s.updated_at || ""}${s.edited_text?.length || 0}`} suffix={suffix} />}
      {a?.status === "ready" && a.duration_seconds && <div className={`mt-2 text-xs ${a.duration_note ? "text-warn" : "text-muted-foreground"}`} data-testid={`audio-duration${suffix}`}>{a.duration_note || `Audio length ${Math.round(a.duration_seconds)}s (slot ${s.duration}s).`}</div>}
      {a?.status === "ready" && a.outdated && <div className="mt-2 text-xs text-warn" data-testid={`audio-outdated${suffix}`}>The script was edited after this audio was made. Re-generate to hear the latest text.</div>}
      {a?.status === "failed" && <div className="mt-2 text-sm text-bad" data-testid={`audio-error${suffix}`}>{a.error}</div>}
      {url && <audio controls src={url} className="mt-3 w-full" style={{ colorScheme: "dark" }} data-testid={`audio-player${suffix}`} />}
    </div>
  );
}
