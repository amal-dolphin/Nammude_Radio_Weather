import { AlertTriangle } from "lucide-react";
import { useMe } from "@/context/MeContext";

export const SetupBanner = () => {
  const { config } = useMe();
  if (!config) return null;
  const missing = [];
  if (!config.here_configured) missing.push("HERE API key (traffic & weather)");
  if (!config.openai_configured) missing.push("OpenAI API key / model (script writing)");
  if (!missing.length) return null;
  return (
    <div data-testid="setup-banner" className="stripe-warn mb-5 flex items-start gap-3 rounded-md border border-warn/40 p-3 text-sm">
      <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warn" />
      <div>
        <div className="font-semibold text-warn">Setup incomplete — generation will fail visibly until fixed</div>
        <div className="text-muted-foreground">Missing on the server: {missing.join(", ")}. No mock data is substituted.</div>
      </div>
    </div>
  );
};
