import { History, Loader2, Mic, Power, Settings as SettingsIcon, Unplug, Wand2 } from "lucide-react";
import { EnginePill, Toasts } from "./components/Feedback";
import { HistoryPage } from "./pages/History";
import { Onboarding } from "./pages/Onboarding";
import { SettingsPage } from "./pages/Settings";
import { StudioPage } from "./pages/Studio";
import { VoicesPage } from "./pages/Voices";
import { useApp, type Route } from "./store";

const NAV: { route: Route; label: string; icon: typeof Wand2 }[] = [
  { route: "studio", label: "Studio", icon: Wand2 },
  { route: "voices", label: "Voices", icon: Mic },
  { route: "history", label: "History", icon: History },
  { route: "settings", label: "Settings", icon: SettingsIcon },
];

function Disconnected() {
  return (
    <div className="overlay">
      <div className="overlay-card">
        <Unplug size={36} />
        <h2>VoiceAICloner isn't running</h2>
        <p className="muted">
          The app in the background has stopped. Start it again by double-clicking <strong>VoiceAICloner</strong> — this page will reconnect by itself.
        </p>
        <p className="small muted">
          <Loader2 className="spin" size={14} /> Trying to reconnect…
        </p>
      </div>
    </div>
  );
}

function Stopped() {
  return (
    <div className="splash">
      <div className="stopped-screen">
        <Power size={40} />
        <h2>VoiceAICloner has stopped</h2>
        <p className="muted">You can close this window. Double-click VoiceAICloner to start it again.</p>
      </div>
    </div>
  );
}

export function App() {
  const { system, connected, stopped, route, go, voices } = useApp();

  if (stopped) return <Stopped />;

  if (!system) {
    return (
      <div className="splash">
        <img src="/icon.svg" alt="" width={64} height={64} />
        {connected ? (
          <p className="muted">
            <Loader2 className="spin" size={16} /> Starting…
          </p>
        ) : (
          <Disconnected />
        )}
      </div>
    );
  }

  if (system.first_run) {
    return (
      <>
        <Onboarding />
        <Toasts />
        {!connected && <Disconnected />}
      </>
    );
  }

  return (
    <div className="shell">
      <nav className="sidebar" aria-label="Main">
        <div className="brand">
          <img src="/icon.svg" alt="" width={28} height={28} />
          <span>VoiceAICloner</span>
        </div>
        {NAV.map(({ route: r, label, icon: Icon }) => (
          <button
            key={r}
            className={`nav-item ${route === r ? "active" : ""}`}
            onClick={() => go(r)}
            aria-current={route === r ? "page" : undefined}
            aria-label={label}
            title={label}
          >
            <Icon size={20} />
            <span>{label}</span>
            {r === "voices" && voices.length > 0 && <span className="nav-count">{voices.length}</span>}
          </button>
        ))}
        <div className="grow" />
        <div className="sidebar-foot">
          <EnginePill />
          {system.fake && (
            <span className="badge warn demo-badge" title="Demo mode — no real AI model is used">
              Demo<span> mode</span>
            </span>
          )}
        </div>
      </nav>
      <main className="content">
        <div className={route === "studio" ? "" : "hidden"}>
          <StudioPage />
        </div>
        {route === "voices" && <VoicesPage />}
        {route === "history" && <HistoryPage />}
        {route === "settings" && <SettingsPage />}
      </main>
      <Toasts />
      {!connected && <Disconnected />}
    </div>
  );
}
