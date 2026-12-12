import { useCallback, useEffect, useState, type ReactNode } from "react";
import { api, setSignedOutHandler } from "./api";
import { ToastHost } from "./components/ui";
import Login from "./pages/Login";
import PhonesPage from "./pages/Phones";
import ScreenPage from "./pages/Screen";
import WallView from "./pages/Wall";
import { FullScreenProvider, useFullScreen } from "./components/useFullScreen";
import { readLast, readView, screenTarget } from "./screenView";
import JobsPage from "./pages/Jobs";
import HealthPage from "./pages/Health";
import AppsPage from "./pages/Apps";
import TestsPage from "./pages/Tests";
import HostPage from "./pages/Host";
import SettingsPage from "./pages/Settings";

type Session = { authenticated: boolean; has_password: boolean; version: string; passwd_command?: string };

export function navigate(to: string) {
  if (to !== location.pathname + location.search) {
    history.pushState(null, "", to);
    window.dispatchEvent(new PopStateEvent("popstate"));
  }
}

function usePath() {
  const [path, setPath] = useState(location.pathname);
  useEffect(() => {
    const on = () => setPath(location.pathname);
    window.addEventListener("popstate", on);
    return () => window.removeEventListener("popstate", on);
  }, []);
  return path;
}

// desktopOnly: left out of the phone-size bottom bar (8 items don't fit); the Phones page links to screens.
const NAV: { to: string; label: string; icon: ReactNode; desktopOnly?: boolean }[] = [
  { to: "/", label: "Phones", icon: <path d="M7 2.5h6a1.5 1.5 0 0 1 1.5 1.5v12a1.5 1.5 0 0 1-1.5 1.5H7A1.5 1.5 0 0 1 5.5 16V4A1.5 1.5 0 0 1 7 2.5Zm2 12h2" /> },
  { to: "/screen", label: "Screen", icon: <path d="M3 4.5h14v9H3zM7.5 16.5h5M10 13.5v3" />, desktopOnly: true },
  { to: "/apps", label: "Apps", icon: <path d="M10 2.5l6.5 3.5v8L10 17.5 3.5 14V6zM3.5 6L10 9.5 16.5 6M10 9.5v8" /> },
  { to: "/tests", label: "Tests", icon: <path d="M3.5 5.5l1.5 1.5 2.5-2.5M10 6h6.5M3.5 12l1.5 1.5 2.5-2.5M10 12.5h6.5" /> },
  { to: "/jobs", label: "Jobs", icon: <path d="M6 4.5l8 5.5-8 5.5z" /> },
  { to: "/health", label: "Health", icon: <path d="M2.5 11h3l2-5 3 9 2-6 1.5 2h3.5" /> },
  { to: "/host", label: "Host", icon: <path d="M3.5 4h13v5h-13zM3.5 11h13v5h-13zM6 6.5h.01M6 13.5h.01" /> },
  { to: "/settings", label: "Settings", icon: <path d="M4 5.5h12M4 10h12M4 14.5h12M7 4v3M13 8.5v3M9 13v3" /> },
];

function NavLink({ to, href, label, icon, active, compact }: { to: string; href?: string; label: string; icon: ReactNode; active: boolean; compact?: boolean }) {
  const dest = href ?? to;
  return (
    <a
      href={dest}
      onClick={(e) => {
        if (e.metaKey || e.ctrlKey) return;
        e.preventDefault();
        navigate(dest);
      }}
      aria-current={active ? "page" : undefined}
      className={
        compact
          ? `flex flex-1 flex-col items-center gap-0.5 py-2 text-[0.75rem] font-medium ${active ? "text-cobalt" : "text-muted"}`
          : `flex items-center gap-3 rounded-md px-3 py-2 font-medium ${active ? "bg-white text-ink shadow-[inset_3px_0_0_var(--color-cobalt)]" : "text-muted hover:text-ink"}`
      }
    >
      <svg width="20" height="20" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
        {icon}
      </svg>
      {label}
    </a>
  );
}

function Shell({ session, onSignOut }: { session: Session; onSignOut: () => void }) {
  const path = usePath();
  const section = "/" + (path.split("/")[1] ?? "");
  let page: ReactNode;
  const screenSerial = section === "/screen" ? decodeURIComponent(path.split("/")[2] ?? "") : "";
  const wall = section === "/screen" && !screenSerial;
  const fullState = useFullScreen();
  // Only the Screen pages have a full-screen layout; the other pages keep the sidebar in a full window.
  const fs = { on: fullState.on && section === "/screen", toggle: fullState.toggle };
  if (section === "/screen") page = screenSerial ? <ScreenPage serial={screenSerial} /> : <WallView />;
  else if (section === "/apps") page = <AppsPage />;
  else if (section === "/tests") page = <TestsPage runId={decodeURIComponent(path.split("/")[2] ?? "")} />;
  else if (section === "/jobs") page = <JobsPage />;
  else if (section === "/health") page = <HealthPage />;
  else if (section === "/host") page = <HostPage />;
  else if (section === "/settings") page = <SettingsPage onPasswordChanged={onSignOut} />;
  else page = <PhonesPage />;

  return (
    <FullScreenProvider value={fs}>
    <div className={fs.on ? "min-h-screen" : "min-h-screen md:grid md:grid-cols-[13.5rem_1fr]"}>
      <aside className={`border-r border-line ${fs.on ? "hidden" : "hidden md:flex md:flex-col md:gap-6 md:px-4 md:py-6"}`}>
        <div className="flex items-center gap-2 px-1">
          <span className="tape text-xl">PF</span>
          <span className="text-lg leading-tight font-semibold">Phone farm</span>
        </div>
        <nav className="flex flex-col gap-1" aria-label="Main">
          {NAV.map((n) => (
            <NavLink key={n.to} {...n} href={n.to === "/screen" ? screenTarget(readView(), readLast()) : n.to} active={n.to === section} />
          ))}
        </nav>
        <div className="mt-auto px-1 text-[0.85rem] text-muted">
          <button className="font-medium hover:text-ink" onClick={onSignOut}>
            Sign out
          </button>
          <p className="mt-1">Dashboard {session.version}</p>
        </div>
      </aside>
      <main className={fs.on ? "w-full min-w-0 p-2" : `mx-auto w-full min-w-0 px-4 pt-5 pb-28 sm:px-6 md:py-8 ${wall ? "" : "max-w-[1180px]"}`}>{page}</main>
      <nav className={`fixed inset-x-0 bottom-0 z-30 border-t border-line bg-panel/95 backdrop-blur md:hidden ${fs.on ? "hidden" : "flex"}`} aria-label="Main">
        {NAV.filter((n) => !n.desktopOnly).map((n) => (
          <NavLink key={n.to} {...n} active={n.to === section} compact />
        ))}
      </nav>
    </div>
    </FullScreenProvider>
  );
}

export default function App() {
  const [session, setSession] = useState<Session | null>(null);

  const check = useCallback(async () => {
    try {
      setSession(await api<Session>("/api/session"));
    } catch {
      setSession({ authenticated: false, has_password: true, version: "", passwd_command: "" });
    }
  }, []);

  useEffect(() => {
    check();
    setSignedOutHandler(() => setSession((s) => (s ? { ...s, authenticated: false } : s)));
  }, [check]);

  const signOut = useCallback(async () => {
    await api("/api/logout", { method: "POST" }).catch(() => {});
    setSession((s) => (s ? { ...s, authenticated: false } : s));
  }, []);

  if (!session) return null;
  return (
    <ToastHost>
      {session.authenticated ? <Shell session={session} onSignOut={signOut} /> : <Login hasPassword={session.has_password} passwdCommand={session.passwd_command || "sudo pf-dashboard-passwd"} onSignedIn={check} />}
    </ToastHost>
  );
}
