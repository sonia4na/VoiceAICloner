export type Status = "ok" | "warn" | "bad";

export interface Settings {
  model_key: string;
  language: string;
  temperature: number;
  sentence_pause_ms: number;
  paragraph_pause_ms: number;
  normalize: boolean;
  clone_mode: "icl" | "xvec";
  auto_transcribe: boolean;
  default_voice_id: string | null;
  last_voice_id: string | null;
  first_run_complete: boolean;
  output_format: "wav" | "mp3";
}

export interface Device {
  backend: "cuda" | "metal" | "mps" | "cpu" | "fake";
  name: string;
  label: string;
  vram_gb: number | null;
  speed: "fast" | "ok" | "slow";
  platform: string;
}

export interface EngineInfo {
  state: "idle" | "loading" | "warming" | "ready" | "error";
  message: string;
  model_key: string | null;
  error: string | null;
  fallback_reason: string | null;
  engine: { backend: string; engine: string; label: string; streaming: boolean } | null;
}

export interface ModelStatus {
  key: string;
  label: string;
  description: string;
  kind: "base" | "design" | "asr";
  size_mb: number;
  optional: boolean;
  tags: string[];
  installed: boolean;
  downloading: boolean;
  progress: number;
  downloaded_mb: number;
  total_mb: number;
  speed_mbps: number;
  eta_s: number | null;
  error: string | null;
}

export interface SystemInfo {
  version: string;
  device: Device;
  engine: EngineInfo;
  settings: Settings;
  first_run: boolean;
  languages: string[];
  data_dir: string;
  voice_count: number;
  models: ModelStatus[];
  fake: boolean;
  platform: string;
}

export interface Style {
  id: string;
  label: string;
  ref_text: string;
  file: string;
  original: string | null;
  duration: number;
  created_at: string;
}

export interface Voice {
  id: string;
  name: string;
  language: string;
  source: "recording" | "upload" | "design";
  design_prompt: string | null;
  created_at: string;
  updated_at: string;
  default_style_id: string;
  favorite: boolean;
  styles: Style[];
}

export interface Take {
  file: string;
  duration: number;
  seed: number | null;
  text: string;
}

export interface Segment {
  index: number;
  text: string;
  pause_after_ms: number;
  takes: Take[];
  active: number;
}

export interface HistoryItem {
  id: string;
  created_at: string;
  updated_at?: string;
  title: string | null;
  text: string;
  voice_id: string;
  voice_name: string;
  style_id: string;
  style_label?: string;
  duration: number;
  favorite: boolean;
  model_key: string;
  language: string;
  peaks: number[];
  seed: number;
  lead_ms?: number;
  segments?: Segment[];
  gen_seconds?: number;
  speed?: number;
  engine?: string;
  params?: Record<string, unknown>;
}

export interface QualityReport {
  duration: number;
  speech_duration: number;
  overall: Status;
  checks: { key: string; label: string; status: Status; message: string }[];
}

export interface PlanSegment {
  index: number;
  text: string;
  pause_after_ms: number;
}

export interface DesignPreview {
  id: string;
  text: string;
  instruct: string;
  language: string;
  duration: number;
  seed: number;
}

export type JobEvent =
  | { seq: number; type: "queued"; position: number }
  | { seq: number; type: "status"; message: string }
  | { seq: number; type: "plan"; lead_ms: number; seed: number; segments: PlanSegment[] }
  | { seq: number; type: "segment_start"; index: number }
  | { seq: number; type: "audio"; index: number; chunk: number; pcm: string }
  | { seq: number; type: "segment_done"; index: number; duration: number }
  | { seq: number; type: "done"; item?: HistoryItem; preview?: DesignPreview }
  | { seq: number; type: "error"; message: string }
  | { seq: number; type: "cancelled" };

export type AppEvent =
  | { seq: number; type: "engine"; engine: EngineInfo }
  | { seq: number; type: "download"; model: ModelStatus };

export class ApiError extends Error {
  status: number;
  code?: string;
  modelKey?: string;
  constructor(message: string, status: number, code?: string, modelKey?: string) {
    super(message);
    this.status = status;
    this.code = code;
    this.modelKey = modelKey;
  }
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const init: RequestInit = { method, headers: {} };
  if (body instanceof FormData) {
    init.body = body;
  } else if (body !== undefined) {
    init.body = JSON.stringify(body);
    (init.headers as Record<string, string>)["Content-Type"] = "application/json";
  }
  let res: Response;
  try {
    res = await fetch(`/api${path}`, init);
  } catch {
    throw new ApiError("Can't reach VoiceAICloner. Is the app still running?", 0);
  }
  if (!res.ok) {
    let detail = res.statusText;
    let code: string | undefined;
    let modelKey: string | undefined;
    try {
      const data = await res.json();
      code = data.code;
      modelKey = data.model_key;
      if (typeof data.detail === "string") detail = data.detail;
      else if (Array.isArray(data.detail)) detail = data.detail.map((d: { msg: string }) => d.msg).join("; ");
    } catch {
      /* not JSON */
    }
    throw new ApiError(detail || `Request failed (${res.status})`, res.status, code, modelKey);
  }
  return (await res.json()) as T;
}

export const api = {
  get: <T>(path: string) => request<T>("GET", path),
  post: <T>(path: string, body?: unknown) => request<T>("POST", path, body ?? {}),
  put: <T>(path: string, body?: unknown) => request<T>("PUT", path, body ?? {}),
  patch: <T>(path: string, body?: unknown) => request<T>("PATCH", path, body ?? {}),
  del: <T>(path: string) => request<T>("DELETE", path),
};

/** Reads a server-sent-event stream with fetch so we control reconnection and stop on terminal events. */
export async function streamEvents<E extends { seq: number; type: string }>(
  path: string,
  onEvent: (ev: E) => void,
  signal: AbortSignal,
  opts: { terminal?: string[]; reconnect?: boolean; maxFailures?: number; onOpen?: () => void } = {},
): Promise<void> {
  const terminal = new Set(opts.terminal ?? ["done", "error", "cancelled"]);
  const reconnect = opts.reconnect ?? true;
  const maxFailures = opts.maxFailures ?? 6;
  let lastSeq = 0;
  let failures = 0;
  while (!signal.aborted) {
    try {
      const sep = path.includes("?") ? "&" : "?";
      const res = await fetch(`/api${path}${lastSeq ? `${sep}after=${lastSeq}` : ""}`, { signal });
      if (!res.ok || !res.body) throw new ApiError(`Stream failed (${res.status})`, res.status);
      failures = 0;
      opts.onOpen?.();
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        let idx: number;
        while ((idx = buffer.indexOf("\n\n")) >= 0) {
          const block = buffer.slice(0, idx);
          buffer = buffer.slice(idx + 2);
          const data = block
            .split("\n")
            .filter((l) => l.startsWith("data: "))
            .map((l) => l.slice(6))
            .join("\n");
          if (!data) continue;
          const ev = JSON.parse(data) as E;
          lastSeq = ev.seq;
          onEvent(ev);
          if (terminal.has(ev.type)) return;
        }
      }
      if (!reconnect) return;
    } catch (err) {
      if (signal.aborted) return;
      if (err instanceof ApiError && err.status === 404) throw err;
      failures += 1;
      if (failures > maxFailures) throw err;
    }
    await new Promise((r) => setTimeout(r, Math.min(5000, 400 * 2 ** failures)));
  }
}

export function formatDuration(seconds: number): string {
  if (!isFinite(seconds) || seconds < 0) seconds = 0;
  const m = Math.floor(seconds / 60);
  const s = Math.floor(seconds % 60);
  return `${m}:${s.toString().padStart(2, "0")}`;
}

export function formatSize(mb: number): string {
  return mb >= 1000 ? `${(mb / 1000).toFixed(1)} GB` : `${Math.round(mb)} MB`;
}

export function formatEta(seconds: number | null): string {
  if (seconds == null) return "";
  if (seconds < 60) return `${Math.max(1, Math.round(seconds))} s left`;
  return `${Math.round(seconds / 60)} min left`;
}

export function timeAgo(iso: string): string {
  const then = new Date(iso).getTime();
  const diff = (Date.now() - then) / 1000;
  if (diff < 60) return "just now";
  if (diff < 3600) return `${Math.floor(diff / 60)} min ago`;
  if (diff < 86400) return `${Math.floor(diff / 3600)} h ago`;
  if (diff < 7 * 86400) return `${Math.floor(diff / 86400)} d ago`;
  return new Date(then).toLocaleDateString();
}

export function historyDate(id: string, created: string): string {
  const d = new Date(created);
  return isNaN(d.getTime()) ? id : d.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}
