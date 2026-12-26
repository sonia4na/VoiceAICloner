import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import {
  api,
  ApiError,
  streamEvents,
  type AppEvent,
  type EngineInfo,
  type HistoryItem,
  type ModelStatus,
  type Settings,
  type SystemInfo,
  type Voice,
} from "./api";

export type Route = "studio" | "voices" | "history" | "settings";
const ROUTES: Route[] = ["studio", "voices", "history", "settings"];

export interface Toast {
  id: number;
  kind: "success" | "error" | "info";
  message: string;
  detail?: string;
}

export interface StudioRequest {
  text?: string;
  voiceId?: string;
  item?: HistoryItem;
  nonce: number;
}

interface AppState {
  system: SystemInfo | null;
  settings: Settings | null;
  engine: EngineInfo | null;
  models: Record<string, ModelStatus>;
  voices: Voice[];
  voicesLoaded: boolean;
  connected: boolean;
  stopped: boolean;
  quitApp: () => Promise<void>;
  route: Route;
  go: (r: Route) => void;
  refreshSystem: () => Promise<void>;
  refreshVoices: () => Promise<Voice[]>;
  updateSettings: (patch: Partial<Settings>) => Promise<void>;
  downloadModel: (key: string) => Promise<void>;
  cancelDownload: (key: string) => Promise<void>;
  deleteModel: (key: string) => Promise<void>;
  toast: (message: string, kind?: Toast["kind"], detail?: string) => void;
  toastError: (err: unknown) => void;
  toasts: Toast[];
  dismissToast: (id: number) => void;
  studioRequest: StudioRequest | null;
  openInStudio: (req: Omit<StudioRequest, "nonce">) => void;
  historyVersion: number;
  bumpHistory: () => void;
}

const Ctx = createContext<AppState | null>(null);

function routeFromHash(): Route {
  const h = window.location.hash.replace(/^#\/?/, "") as Route;
  return ROUTES.includes(h) ? h : "studio";
}

export function AppProvider({ children }: { children: ReactNode }) {
  const [system, setSystem] = useState<SystemInfo | null>(null);
  const [settings, setSettings] = useState<Settings | null>(null);
  const [engine, setEngine] = useState<EngineInfo | null>(null);
  const [models, setModels] = useState<Record<string, ModelStatus>>({});
  const [voices, setVoices] = useState<Voice[]>([]);
  const [voicesLoaded, setVoicesLoaded] = useState(false);
  const [connected, setConnected] = useState(true);
  const [stopped, setStopped] = useState(false);
  const eventsCtrl = useRef<AbortController | null>(null);
  const [route, setRoute] = useState<Route>(routeFromHash());
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [studioRequest, setStudioRequest] = useState<StudioRequest | null>(null);
  const [historyVersion, setHistoryVersion] = useState(0);
  const toastId = useRef(0);

  const dismissToast = useCallback((id: number) => setToasts((t) => t.filter((x) => x.id !== id)), []);

  const toast = useCallback(
    (message: string, kind: Toast["kind"] = "success", detail?: string) => {
      const id = ++toastId.current;
      setToasts((t) => [...t.slice(-3), { id, kind, message, detail }]);
      window.setTimeout(() => dismissToast(id), kind === "error" ? 9000 : 4000);
    },
    [dismissToast],
  );

  const toastError = useCallback(
    (err: unknown) => {
      const msg = err instanceof Error ? err.message : String(err);
      toast(msg, "error");
    },
    [toast],
  );

  const refreshSystem = useCallback(async () => {
    const s = await api.get<SystemInfo>("/system");
    setSystem(s);
    setSettings(s.settings);
    setEngine(s.engine);
    setModels(Object.fromEntries(s.models.map((m) => [m.key, m])));
    setConnected(true);
  }, []);

  const refreshVoices = useCallback(async () => {
    const v = await api.get<Voice[]>("/voices");
    setVoices(v);
    setVoicesLoaded(true);
    return v;
  }, []);

  const updateSettings = useCallback(async (patch: Partial<Settings>) => {
    const s = await api.put<Settings>("/settings", patch);
    setSettings(s);
    setSystem((prev) => (prev ? { ...prev, settings: s, first_run: !s.first_run_complete } : prev));
  }, []);

  const downloadModel = useCallback(
    async (key: string) => {
      try {
        const st = await api.post<ModelStatus>(`/models/${key}/download`);
        setModels((m) => ({ ...m, [key]: st }));
      } catch (e) {
        toastError(e);
      }
    },
    [toastError],
  );

  const cancelDownload = useCallback(async (key: string) => {
    const st = await api.post<ModelStatus>(`/models/${key}/cancel`);
    setModels((m) => ({ ...m, [key]: st }));
  }, []);

  const deleteModel = useCallback(
    async (key: string) => {
      try {
        const st = await api.del<ModelStatus>(`/models/${key}`);
        setModels((m) => ({ ...m, [key]: st }));
      } catch (e) {
        toastError(e);
      }
    },
    [toastError],
  );

  const go = useCallback((r: Route) => {
    window.location.hash = `/${r}`;
    setRoute(r);
  }, []);

  const openInStudio = useCallback(
    (req: Omit<StudioRequest, "nonce">) => {
      setStudioRequest({ ...req, nonce: Date.now() });
      go("studio");
    },
    [go],
  );

  const bumpHistory = useCallback(() => setHistoryVersion((v) => v + 1), []);

  useEffect(() => {
    const onHash = () => setRoute(routeFromHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  useEffect(() => {
    refreshSystem().catch(() => setConnected(false));
    refreshVoices().catch(() => undefined);
  }, [refreshSystem, refreshVoices]);

  useEffect(() => {
    const ctrl = new AbortController();
    eventsCtrl.current = ctrl;
    const run = async () => {
      let down = false;
      while (!ctrl.signal.aborted) {
        try {
          await streamEvents<AppEvent>(
            "/events",
            (ev) => {
              if (ev.type === "engine") setEngine(ev.engine);
              if (ev.type === "download") setModels((m) => ({ ...m, [ev.model.key]: ev.model }));
            },
            ctrl.signal,
            {
              terminal: [],
              reconnect: false,
              maxFailures: 0,
              onOpen: () => {
                if (!down) return;
                down = false;
                refreshSystem().catch(() => undefined);
                refreshVoices().catch(() => undefined);
              },
            },
          );
        } catch {
          /* fall through to reconnect */
        }
        if (ctrl.signal.aborted) return;
        try {
          await refreshSystem();
        } catch {
          down = true;
          setConnected(false);
        }
        await new Promise((r) => setTimeout(r, 2000));
      }
    };
    void run();
    return () => ctrl.abort();
  }, [refreshSystem, refreshVoices]);

  const quitApp = useCallback(async () => {
    // Stop watching the server first so its disappearance isn't shown as a crash.
    eventsCtrl.current?.abort();
    setStopped(true);
    try {
      await api.post("/shutdown");
    } catch {
      /* server is going away */
    }
    window.close();
  }, []);

  const value = useMemo<AppState>(
    () => ({
      system,
      settings,
      engine,
      models,
      voices,
      voicesLoaded,
      connected,
      stopped,
      quitApp,
      route,
      go,
      refreshSystem,
      refreshVoices,
      updateSettings,
      downloadModel,
      cancelDownload,
      deleteModel,
      toast,
      toastError,
      toasts,
      dismissToast,
      studioRequest,
      openInStudio,
      historyVersion,
      bumpHistory,
    }),
    [
      system,
      settings,
      engine,
      models,
      voices,
      voicesLoaded,
      connected,
      stopped,
      quitApp,
      route,
      go,
      refreshSystem,
      refreshVoices,
      updateSettings,
      downloadModel,
      cancelDownload,
      deleteModel,
      toast,
      toastError,
      toasts,
      dismissToast,
      studioRequest,
      openInStudio,
      historyVersion,
      bumpHistory,
    ],
  );

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useApp(): AppState {
  const ctx = useContext(Ctx);
  if (!ctx) throw new Error("useApp outside provider");
  return ctx;
}

export function isModelMissing(err: unknown): err is ApiError {
  return err instanceof ApiError && err.code === "model_missing";
}
