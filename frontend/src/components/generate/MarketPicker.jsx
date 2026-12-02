import { useMemo, useState } from "react";
import { Check, ChevronsUpDown, Loader2, MapPin } from "lucide-react";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Command, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList } from "@/components/ui/command";
import { tzLabel } from "@/lib/time";

const Row = ({ title, sub, active, right }) => (
  <div className="flex w-full items-center gap-2">
    <Check className={`h-4 w-4 shrink-0 ${active ? "text-primary opacity-100" : "opacity-0"}`} />
    <div className="min-w-0 flex-1">
      <div className="truncate text-sm">{title}</div>
      <div className="truncate text-xs text-muted-foreground">{sub}</div>
    </div>
    {right}
  </div>
);

const matchScore = (value, search) => {
  const v = value.toLowerCase();
  const tokens = search.toLowerCase().replace(/[,–-]/g, " ").split(/\s+/).filter(Boolean);
  if (!tokens.length) return 1;
  if (!tokens.every((t) => v.includes(t))) return 0;
  const words = v.split(/[\s–(),.-]+/);
  const prefix = tokens.filter((t) => words.some((w) => w.startsWith(t))).length / tokens.length;
  return 0.4 + 0.4 * prefix + (v.startsWith(tokens[0]) ? 0.2 : 0);
};

export default function MarketPicker({ dmas, catalog, value, onSelect, onSetup, isAdmin, busySlug, testId = "generate-dma-select", placeholder = "Search all 209 U.S. markets…" }) {
  const [open, setOpen] = useState(false);
  const selected = dmas.find((d) => d.id === value);
  const unconfigured = useMemo(() => catalog.filter((c) => !c.configured_id), [catalog]);
  const rankOf = useMemo(() => Object.fromEntries(catalog.map((c) => [c.configured_id, c.rank])), [catalog]);
  const pick = (fn) => { setOpen(false); fn(); };

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button type="button" data-testid={testId}
          className="flex h-10 w-full min-w-0 items-center gap-2 rounded-md border border-input bg-background px-3 text-left text-sm hover:bg-accent">
          <MapPin className="h-4 w-4 shrink-0 text-muted-foreground" />
          <span className={`min-w-0 flex-1 truncate ${selected ? "" : "text-muted-foreground"}`}>
            {selected ? selected.name : placeholder}
          </span>
          <ChevronsUpDown className="h-4 w-4 shrink-0 opacity-50" />
        </button>
      </PopoverTrigger>
      <PopoverContent className="w-[--radix-popover-trigger-width] min-w-[280px] p-0" align="start">
        <Command filter={matchScore}>
          <CommandInput placeholder="Type a market, city or state (e.g. Houston, TX)" data-testid="market-search-input" />
          <CommandList className="max-h-80">
            <CommandEmpty>No U.S. market matches that.</CommandEmpty>
            <CommandGroup heading="Set up & ready">
              {dmas.map((d) => (
                <CommandItem key={d.id} value={`${d.name} ${d.id} ${d.timezone}`} onSelect={() => pick(() => onSelect(d.id))} data-testid={`market-option-${d.id}`}>
                  <Row title={d.name} sub={`${tzLabel(d.timezone)} time · ${d.coverage_areas.length} area(s)`} active={d.id === value}
                    right={rankOf[d.id] ? <span className="text-xs text-muted-foreground">#{rankOf[d.id]}</span> : null} />
                </CommandItem>
              ))}
            </CommandGroup>
            {isAdmin && <CommandGroup heading="All U.S. markets — pick one to set it up">
              {unconfigured.map((c) => (
                <CommandItem key={c.slug} value={`${c.name} ${c.state} ${c.principal_city} #${c.rank}`} data-testid={`market-option-${c.slug}`}
                  disabled={!isAdmin || !!busySlug} onSelect={() => pick(() => onSetup(c))}>
                  <Row title={`${c.name}${c.name.includes(", ") ? "" : `, ${c.state}`}`} sub={`#${c.rank} · ${tzLabel(c.timezone)} time`}
                    right={busySlug === c.slug ? <Loader2 className="h-4 w-4 animate-spin" />
                      : <span className="text-[11px] text-muted-foreground">{isAdmin ? "Set up" : "Ask admin"}</span>} />
                </CommandItem>
              ))}
            </CommandGroup>}
          </CommandList>
        </Command>
      </PopoverContent>
    </Popover>
  );
}
