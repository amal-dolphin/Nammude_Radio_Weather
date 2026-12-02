import { MapPin } from "lucide-react";

export const coverageSummary = (areas) => {
  const places = [...new Set(areas.map((a) => a.name.replace(/\s+area$/i, "")))];
  const roads = [...new Set(areas.flatMap((a) => a.roads || []))];
  return { places, roads };
};

export default function CoverageSummary({ areas, testId = "coverage-summary" }) {
  const { places, roads } = coverageSummary(areas);
  return (
    <div className="space-y-2 text-sm" data-testid={testId}>
      <div className="flex flex-wrap items-center gap-1.5">
        <MapPin className="h-4 w-4 text-primary" />
        {places.map((p) => <span key={p} className="rounded-full bg-accent px-2.5 py-0.5 text-xs">{p}</span>)}
      </div>
      {roads.length > 0 && (
        <div className="text-xs text-muted-foreground">
          Roads watched: {roads.slice(0, 10).join(", ")}{roads.length > 10 ? ` and ${roads.length - 10} more` : ""}
        </div>
      )}
    </div>
  );
}
