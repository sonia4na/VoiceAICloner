import { AlertCircle, CheckCircle2, Info, X } from "lucide-react";
import { useApp } from "../store";

export function Toasts() {
  const { toasts, dismissToast } = useApp();
  return (
    <div className="toasts" aria-live="polite">
      {toasts.map((t) => (
        <div key={t.id} className={`toast ${t.kind}`}>
          {t.kind === "error" ? <AlertCircle size={18} /> : t.kind === "info" ? <Info size={18} /> : <CheckCircle2 size={18} />}
          <span>{t.message}</span>
          <button className="icon-btn" onClick={() => dismissToast(t.id)} aria-label="Dismiss">
            <X size={14} />
          </button>
        </div>
      ))}
    </div>
  );
}

export function EnginePill() {
  const { engine, system } = useApp();
  if (!engine || !system) return null;
  const state = engine.state;
  const label =
    state === "ready"
      ? "Ready"
      : state === "loading"
        ? "Loading model…"
        : state === "warming"
          ? "Warming up…"
          : state === "error"
            ? "Engine problem"
            : "Idle";
  const title = [system.device.label, engine.engine?.label, engine.fallback_reason, engine.error].filter(Boolean).join("\n");
  return (
    <div className={`engine-pill ${state}`} title={title}>
      <span className="dot" />
      {label}
    </div>
  );
}
