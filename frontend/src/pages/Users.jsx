import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import { Trash2, UserPlus } from "lucide-react";
import { useApi, errMsg } from "@/lib/api";
import { useMe } from "@/context/MeContext";
import { fmt, actorName } from "@/lib/time";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import ConfirmDelete from "@/components/common/ConfirmDelete";

export default function UsersPage() {
  const api = useApi();
  const { me } = useMe();
  const [data, setData] = useState({ roles: [], users: [] });
  const [invites, setInvites] = useState([]);
  const [email, setEmail] = useState("");
  const [role, setRole] = useState("producer");
  const [pending, setPending] = useState(null);

  const load = useCallback(async () => {
    try {
      setData((await api.get("/users")).data);
      setInvites((await api.get("/invites")).data);
    } catch (e) { toast.error(errMsg(e)); }
  }, [api]);
  useEffect(() => { load(); }, [load]);

  const invite = async (e) => {
    e.preventDefault();
    try { await api.post("/invites", { email, role }); toast.success(`Invited ${email}`); setEmail(""); load(); }
    catch (err) { toast.error(errMsg(err)); }
  };
  const setUserRole = async (uid, r) => {
    try { await api.patch(`/users/${uid}/role`, { role: r }); toast.success("Role updated"); load(); } catch (e) { toast.error(errMsg(e)); }
  };
  const confirmDelete = async () => {
    try {
      await api.delete(pending.kind === "user" ? `/users/${pending.id}` : `/invites/${pending.id}`);
      toast.success(pending.kind === "user" ? `${pending.label} deleted` : `Invite for ${pending.label} cancelled`);
      load();
    } catch (e) { toast.error(errMsg(e)); throw e; }
  };
  const inviteRoles = data.roles.filter((r) => r.id !== "pending");

  return (
    <div className="fade-in" data-testid="users-page">
      <div className="eyebrow">Admin</div>
      <h1 className="mb-6 text-2xl font-semibold">Team & access</h1>
      <form onSubmit={invite} className="panel mb-6 flex flex-col gap-3 p-4 sm:flex-row sm:items-end">
        <label className="flex-1"><div className="eyebrow mb-1">Invite by email</div>
          <Input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} placeholder="name@station.com" data-testid="invite-email-input" /></label>
        <label className="sm:w-48"><div className="eyebrow mb-1">Role</div>
          <Select value={role} onValueChange={setRole}>
            <SelectTrigger data-testid="invite-role-select"><SelectValue /></SelectTrigger>
            <SelectContent>{inviteRoles.map((r) => <SelectItem key={r.id} value={r.id}>{r.label}</SelectItem>)}</SelectContent>
          </Select></label>
        <Button type="submit" data-testid="invite-submit-btn"><UserPlus className="mr-2 h-4 w-4" />Send invite</Button>
      </form>
      <p className="mb-6 text-xs text-muted-foreground">
        Invited people sign up at this app's sign-up page with the invited email. Anyone else who signs up gets no access until an admin invites them or sets a role.
      </p>
      <div className="eyebrow mb-2">Pending invites</div>
      <div className="panel mb-8 divide-y divide-border" data-testid="invites-list">
        {invites.filter((i) => i.status === "pending").map((i) => (
          <div key={i.id} className="flex flex-wrap items-center gap-3 p-3 text-sm">
            <span className="font-medium">{i.email}</span><span className="text-muted-foreground">{i.role}</span>
            <span className="text-xs text-muted-foreground">by {actorName(i.invited_by)} · {fmt(i.created_at)}</span>
            <Button size="sm" variant="ghost" className="ml-auto text-bad" onClick={() => setPending({ kind: "invite", id: i.id, label: i.email })} data-testid={`revoke-invite-${i.id}`}>Revoke</Button>
          </div>
        ))}
        {!invites.some((i) => i.status === "pending") && <div className="p-3 text-sm text-muted-foreground">No pending invites.</div>}
      </div>
      <div className="eyebrow mb-2">People</div>
      <div className="panel divide-y divide-border" data-testid="users-list">
        {data.users.map((u) => (
          <div key={u.user_id} className="flex flex-col gap-2 p-3 text-sm sm:flex-row sm:items-center" data-testid={`user-row-${u.user_id}`}>
            <div className="min-w-0 flex-1"><div className="truncate font-medium">{u.name || u.email || u.user_id}</div><div className="truncate text-xs text-muted-foreground">{u.email}</div></div>
            <Select value={u.role} onValueChange={(r) => setUserRole(u.user_id, r)} disabled={u.user_id === me.user_id}>
              <SelectTrigger className="sm:w-48" data-testid={`user-role-select-${u.user_id}`}><SelectValue /></SelectTrigger>
              <SelectContent>{data.roles.map((r) => <SelectItem key={r.id} value={r.id}>{r.label}</SelectItem>)}</SelectContent>
            </Select>
            <Button size="icon" variant="ghost" className="text-muted-foreground hover:text-bad" disabled={u.user_id === me.user_id}
              title={u.user_id === me.user_id ? "You can't delete yourself" : "Delete this person"}
              onClick={() => setPending({ kind: "user", id: u.user_id, label: u.name || u.email || "this person" })} data-testid={`user-delete-${u.user_id}`}>
              <Trash2 className="h-4 w-4" />
            </Button>
          </div>
        ))}
      </div>
      <ConfirmDelete open={!!pending} onOpenChange={(v) => !v && setPending(null)}
        title={pending?.kind === "user" ? `Delete ${pending?.label}?` : `Revoke invite for ${pending?.label}?`}
        warning={pending?.kind === "user" ? "They lose access right away. If they sign in again they will have no access until re-invited." : "The invite link stops working."}
        onConfirm={confirmDelete} testId="confirm-delete-person" />
    </div>
  );
}
