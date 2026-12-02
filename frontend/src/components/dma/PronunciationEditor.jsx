import { useState } from "react";
import { Plus, X } from "lucide-react";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";

export default function PronunciationEditor({ value, onChange }) {
  const [term, setTerm] = useState("");
  const [say, setSay] = useState("");
  const add = () => {
    if (!term.trim() || !say.trim()) return;
    onChange([...value.filter((r) => r.term.toLowerCase() !== term.trim().toLowerCase()), { term: term.trim(), say: say.trim() }]);
    setTerm("");
    setSay("");
  };
  return (
    <div className="space-y-2" data-testid="pronunciation-editor">
      {value.map((r, i) => (
        <div key={r.term} className="flex items-center gap-2 text-sm" data-testid={`pronunciation-row-${i}`}>
          <span className="font-mono-ui">{r.term}</span><span className="text-muted-foreground">→ say</span><span>“{r.say}”</span>
          <button type="button" className="ml-auto text-muted-foreground hover:text-bad" onClick={() => onChange(value.filter((_, j) => j !== i))}
            aria-label={`Remove ${r.term}`} data-testid={`pronunciation-remove-${i}`}><X className="h-4 w-4" /></button>
        </div>
      ))}
      <div className="flex flex-wrap gap-2">
        <Input className="w-44" placeholder="Written as, e.g. I-35E" value={term} onChange={(e) => setTerm(e.target.value)} data-testid="pronunciation-term-input" />
        <Input className="flex-1 min-w-40" placeholder="Say it like, e.g. Thirty-five East" value={say} onChange={(e) => setSay(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); add(); } }} data-testid="pronunciation-say-input" />
        <Button type="button" variant="outline" size="sm" onClick={add} data-testid="pronunciation-add-btn"><Plus className="mr-1 h-4 w-4" />Add</Button>
      </div>
    </div>
  );
}
