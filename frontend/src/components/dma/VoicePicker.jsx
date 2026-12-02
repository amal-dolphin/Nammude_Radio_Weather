import { useEffect, useState } from "react";
import { useApi } from "@/lib/api";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";

const AUTO = "__auto__";

export default function VoicePicker({ value, onChange, testId, gender, slot }) {
  const api = useApi();
  const [state, setState] = useState({ loading: true, voices: [], configured: false });
  useEffect(() => {
    api.get("/audio/voices").then((r) => setState({ loading: false, ...r.data }))
      .catch(() => setState({ loading: false, voices: [], configured: false }));
  }, [api]);

  if (!state.loading && !state.configured) {
    return <Input value={value} onChange={(e) => onChange(e.target.value)} placeholder="Add an ElevenLabs key to pick from a list" data-testid={testId} />;
  }
  const known = state.voices.some((v) => v.voice_id === value);
  const list = [...state.voices].sort((a, b) => (b.labels?.gender === gender) - (a.labels?.gender === gender));
  const defId = state.defaults?.[slot];
  const def = defId && state.voices.find((v) => v.voice_id === defId);
  const autoLabel = defId ? `Station default (${def ? def.name : defId}${def?.category === "cloned" ? ", cloned" : ""})` : `Automatic (${gender || "first"} ready-made voice)`;
  return (
    <Select value={value || AUTO} onValueChange={(v) => onChange(v === AUTO ? "" : v)} disabled={state.loading}>
      <SelectTrigger data-testid={testId}><SelectValue placeholder={state.loading ? "Loading voices…" : "Choose a voice"} /></SelectTrigger>
      <SelectContent>
        <SelectItem value={AUTO}>{autoLabel}</SelectItem>
        {list.map((v) => (
          <SelectItem key={v.voice_id} value={v.voice_id}>
            {v.name}{v.labels?.gender ? ` · ${v.labels.gender}` : ""}{v.labels?.accent ? ` · ${v.labels.accent}` : ""}{v.category === "cloned" ? " · cloned" : ""}
          </SelectItem>
        ))}
        {value && !known && <SelectItem value={value}>Voice ID {value}</SelectItem>}
      </SelectContent>
    </Select>
  );
}
