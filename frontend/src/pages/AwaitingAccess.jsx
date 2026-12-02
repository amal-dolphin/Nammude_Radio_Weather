import { UserButton } from "@clerk/react";
import { Lock } from "lucide-react";
import { Button } from "@/components/ui/button";

export default function AwaitingAccess({ me, error, onRetry }) {
  return (
    <div className="flex min-h-screen items-center justify-center p-6">
      <div className="panel w-full max-w-md p-8 text-center fade-in" data-testid="awaiting-access">
        <Lock className="mx-auto mb-4 h-8 w-8 text-primary" />
        <h1 className="text-xl font-semibold">{error ? "Couldn't load your account" : "Waiting for an invitation"}</h1>
        <p className="mt-2 text-sm text-muted-foreground">
          {error ? error : `You're signed in as ${me?.email || "this account"}, but no admin has invited this email yet. Ask your station admin to invite you, then refresh.`}
        </p>
        <div className="mt-6 flex items-center justify-center gap-3">
          <Button data-testid="awaiting-retry-btn" onClick={onRetry}>Check again</Button>
          <UserButton />
        </div>
      </div>
    </div>
  );
}
