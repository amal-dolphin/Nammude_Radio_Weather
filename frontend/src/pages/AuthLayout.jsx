import { Radio } from "lucide-react";

export default function AuthLayout({ children }) {
  return (
    <div className="flex min-h-screen bg-background">
      <div className="relative hidden flex-1 flex-col justify-between overflow-hidden border-r border-border bg-card p-12 lg:flex">
        <div className="flex items-center gap-2">
          <Radio className="h-6 w-6 text-primary" />
          <span className="text-lg font-semibold">AirDesk</span>
        </div>
        <div className="max-w-md">
          <div className="eyebrow mb-3 text-primary">Control room · invite only</div>
          <h1 className="text-4xl font-semibold leading-tight sm:text-5xl">Traffic & weather copy, ready before the hour.</h1>
          <p className="mt-4 text-base text-muted-foreground">
            Live HERE traffic and weather, written for air in English or മലയാളം.
          </p>
        </div>
        <div />
      </div>
      <div className="flex flex-1 flex-col items-center justify-center gap-4 p-4">
        {children}
        <p className="max-w-sm text-center text-xs text-muted-foreground">Access is by invitation. If you have not been invited, ask your station admin.</p>
      </div>
    </div>
  );
}
