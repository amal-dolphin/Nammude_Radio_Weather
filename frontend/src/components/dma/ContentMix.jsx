const LENGTHS = [["60", "60 sec"], ["90", "90 sec"], ["120", "2 min"], ["150", "2½ min"]];
const COLS = [["traffic", "Traffic", 8], ["weather", "Weather", 4], ["news", "Local news", 4]];

export default function ContentMix({ value, onChange }) {
  const set = (len, k, v) => onChange({ ...value, [len]: { ...value[len], [k]: Math.max(0, Math.min(Number(v) || 0, COLS.find((c) => c[0] === k)[2])) } });
  return (
    <div className="overflow-x-auto" data-testid="content-mix">
      <table className="w-full max-w-lg text-sm">
        <thead>
          <tr className="text-left text-xs text-muted-foreground">
            <th className="py-1.5 pr-3 font-medium">Update length</th>
            {COLS.map(([k, l]) => <th key={k} className="px-2 py-1.5 font-medium">{l}</th>)}
          </tr>
        </thead>
        <tbody>
          {LENGTHS.map(([len, label]) => (
            <tr key={len} className="border-t border-border">
              <td className="py-1.5 pr-3">{label}</td>
              {COLS.map(([k, , max]) => (
                <td key={k} className="px-2 py-1.5">
                  <input type="number" min={0} max={max} value={value[len]?.[k] ?? 0} onChange={(e) => set(len, k, e.target.value)}
                    data-testid={`mix-${len}-${k}`} className="h-8 w-16 rounded-md border border-border bg-background px-2 text-center tabular" />
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      <div className="mt-2 text-xs text-muted-foreground">Number of items in each update, for Generate Now and scheduled updates. Weather 1 = the usual forecast; extra weather items are alerts or warnings. Fewer are used when there isn't enough reliable information.</div>
    </div>
  );
}
