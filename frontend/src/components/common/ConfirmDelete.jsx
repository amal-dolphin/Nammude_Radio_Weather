import { useState } from "react";
import { AlertTriangle, Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";

export default function ConfirmDelete({ open, onOpenChange, title, warning, onConfirm, testId = "confirm-delete" }) {
  const [step, setStep] = useState(1);
  const [typed, setTyped] = useState("");
  const [busy, setBusy] = useState(false);
  const close = (v) => { if (busy) return; if (!v) { setStep(1); setTyped(""); } onOpenChange(v); };
  const go = async () => {
    setBusy(true);
    let done = false;
    try { await onConfirm(); done = true; } catch { /* error already shown */ } finally { setBusy(false); }
    if (done) { setStep(1); setTyped(""); onOpenChange(false); }
  };
  const ok = typed.trim().toLowerCase() === "delete";
  return (
    <Dialog open={open} onOpenChange={close}>
      <DialogContent data-testid={testId}>
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2"><AlertTriangle className="h-5 w-5 text-bad" />{title}</DialogTitle>
          <DialogDescription>{step === 1 ? warning : "This can't be undone. Type Delete below to confirm."}</DialogDescription>
        </DialogHeader>
        {step === 2 && <Input autoFocus value={typed} onChange={(e) => setTyped(e.target.value)} placeholder="Delete" data-testid={`${testId}-input`}
          onKeyDown={(e) => e.key === "Enter" && ok && !busy && go()} />}
        <DialogFooter className="gap-2">
          <Button variant="outline" disabled={busy} onClick={() => close(false)} data-testid={`${testId}-cancel`}>Cancel</Button>
          {step === 1
            ? <Button variant="destructive" onClick={() => setStep(2)} data-testid={`${testId}-continue`}>Continue</Button>
            : <Button variant="destructive" disabled={!ok || busy} onClick={go} data-testid={`${testId}-confirm`}><Trash2 className="mr-2 h-4 w-4" />Delete</Button>}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
