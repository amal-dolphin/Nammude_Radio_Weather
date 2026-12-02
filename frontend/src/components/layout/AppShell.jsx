import { useEffect, useState } from "react";
import { NavLink, Link, Outlet } from "react-router-dom";
import { UserButton } from "@clerk/react";
import { LayoutGrid, Radio, MapPinned, History, Users, Zap } from "lucide-react";
import { useMe } from "@/context/MeContext";

const NAV = [
  { to: "/", label: "Broadcast Board", short: "Board", icon: LayoutGrid, id: "dashboard", end: true },
  { to: "/generate", label: "Generate", short: "Generate", icon: Zap, id: "generate" },
  { to: "/history", label: "History & Jobs", short: "History", icon: History, id: "history" },
  { to: "/settings/dmas", label: "Scheduling", short: "Schedule", icon: MapPinned, id: "dmas", admin: true },
  { to: "/admin/users", label: "Team & Access", short: "Team", icon: Users, id: "users", admin: true },
];

const ZONES = [
  ["ET", "America/New_York"], ["CT", "America/Chicago"], ["MT", "America/Denver"], ["AZ", "America/Phoenix"],
  ["PT", "America/Los_Angeles"], ["AKT", "America/Anchorage"], ["HT", "Pacific/Honolulu"], ["IST", "Asia/Kolkata"],
];

const Clock = () => {
  const [now, setNow] = useState(new Date());
  useEffect(() => {
    const t = setInterval(() => setNow(new Date()), 1000);
    return () => clearInterval(t);
  }, []);
  return (
    <div data-testid="studio-clock" className="flex min-w-0 items-center gap-4 overflow-x-auto whitespace-nowrap font-mono-ui text-sm tabular [scrollbar-width:none]">
      {ZONES.map(([label, tz]) => (
        <span key={tz} data-testid={`clock-${label.toLowerCase()}`} className={label === "IST" ? "border-l border-border pl-4" : ""}>
          {now.toLocaleTimeString("en-US", { timeZone: tz, hour: "numeric", minute: "2-digit" })}
          <span className="ml-1 text-xs text-muted-foreground">{label}</span>
        </span>
      ))}
    </div>
  );
};

const NavItem = ({ item, mobile }) => (
  <NavLink
    to={item.to}
    end={item.end}
    data-testid={`nav-${item.id}${mobile ? "-mobile" : ""}`}
    className={({ isActive }) =>
      mobile
        ? `flex flex-1 flex-col items-center gap-1 py-2 text-[11px] ${isActive ? "text-primary" : "text-muted-foreground"}`
        : `flex items-center gap-3 rounded-md px-3 py-2 text-sm transition-colors ${isActive ? "bg-primary/10 text-primary" : "text-muted-foreground hover:bg-accent hover:text-foreground"}`
    }
  >
    <item.icon className={mobile ? "h-5 w-5" : "h-4 w-4"} />
    {mobile ? item.short : item.label}
  </NavLink>
);

export default function AppShell() {
  const { me, isAdmin } = useMe();
  const items = NAV.filter((n) => !n.admin || isAdmin);
  return (
    <div className="min-h-screen bg-background">
      <aside className="fixed inset-y-0 left-0 hidden w-60 flex-col border-r border-border bg-card lg:flex">
        <div className="flex items-center gap-2 px-5 py-5">
          <Radio className="h-5 w-5 text-primary" />
          <div>
            <div className="text-[15px] font-semibold leading-tight">AirDesk</div>
            <div className="eyebrow">Traffic & Weather</div>
          </div>
        </div>
        <nav className="flex flex-col gap-1 px-3">{items.map((i) => <NavItem key={i.id} item={i} />)}</nav>
      </aside>
      <div className="lg:pl-60">
        <header className="sticky top-0 z-30 flex h-14 items-center gap-3 border-b border-border bg-background/85 px-4 backdrop-blur-md sm:px-6">
          <Radio className="h-5 w-5 text-primary lg:hidden" />
          <Clock />
          <div className="ml-auto flex shrink-0 items-center gap-3">
            <span data-testid="current-role" className="hidden text-xs text-muted-foreground sm:inline">{me?.role_label}</span>
            <Link to="/generate" data-testid="header-generate-now-btn"
              className="inline-flex h-9 items-center gap-2 rounded-md bg-primary px-3 text-sm font-semibold text-primary-foreground transition-colors hover:bg-primary/90">
              <Zap className="h-4 w-4" /> <span className="hidden sm:inline">Generate Now</span>
            </Link>
            <UserButton />
          </div>
        </header>
        <main className="mx-auto max-w-[1400px] px-4 pb-24 pt-6 sm:px-6 lg:pb-10">
          <Outlet />
        </main>
      </div>
      <nav className="fixed inset-x-0 bottom-0 z-30 flex border-t border-border bg-card lg:hidden">
        {items.map((i) => <NavItem key={i.id} item={i} mobile />)}
      </nav>
    </div>
  );
}
