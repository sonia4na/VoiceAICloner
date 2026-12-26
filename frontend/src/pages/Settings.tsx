import { useState } from "react";
import { Cpu, FolderOpen, MonitorUp, Power, RefreshCw, RotateCcw } from "lucide-react";
import { api, formatSize } from "../api";
import { Confirm } from "../components/Modal";
import { ModelRow } from "../components/Models";
import { useApp } from "../store";

export function SettingsPage() {
  const { system, settings, engine, models, voices, updateSettings, toast, toastError } = useApp();
  const [quitting, setQuitting] = useState(false);
  const [stopped, setStopped] = useState(false);

  if (!system || !settings) return null;

  const openFolder = async (which: string) => {
    try {
      await api.post("/open-folder", { which });
    } catch (err) {
      toastError(err);
    }
  };

  const reload = async () => {
    try {
      await api.post("/engine/reload");
      toast("Reloading the voice engine…", "info");
    } catch (err) {
      toastError(err);
    }
  };

  const quit = async () => {
    try {
      await api.post("/shutdown");
    } catch {
      /* server is going away */
    }
    setStopped(true);
  };

  const addShortcut = async () => {
    try {
      await api.post("/shortcut");
      toast("Added VoiceAICloner to your Desktop and Start menu.", "success");
    } catch (err) {
      toastError(err);
    }
  };

  const set = (patch: Parameters<typeof updateSettings>[0]) => void updateSettings(patch).catch(toastError);
  const order = ["base-1.7b", "base-0.6b", "design-1.7b", "whisper"];
  const modelList = Object.values(models).sort((a, b) => order.indexOf(a.key) - order.indexOf(b.key));
  const used = modelList.filter((m) => m.installed).reduce((s, m) => s + m.size_mb, 0);

  if (stopped) {
    return (
      <div className="stopped-screen">
        <Power size={40} />
        <h2>VoiceAICloner has stopped</h2>
        <p className="muted">You can close this window. Double-click VoiceAICloner to start it again.</p>
      </div>
    );
  }

  return (
    <div className="page settings">
      <header className="page-head">
        <div>
          <h1>Settings</h1>
          <p className="muted">Everything runs privately on this computer.</p>
        </div>
      </header>

      <section className="card">
        <h2>
          <Cpu size={18} /> This computer
        </h2>
        <div className="kv">
          <span>Processor used</span>
          <strong>{system.device.label}</strong>
          <span>Voice engine</span>
          <strong>
            {engine?.engine?.label ?? "Not loaded yet"}
            {engine?.state === "loading" || engine?.state === "warming" ? " (loading…)" : ""}
          </strong>
          {system.device.speed === "slow" && (
            <>
              <span />
              <span className="warn-text small">No graphics card was found, so generating will be slow. The “Fast” model helps.</span>
            </>
          )}
          {engine?.fallback_reason && (
            <>
              <span />
              <span className="small muted">{engine.fallback_reason}</span>
            </>
          )}
          {engine?.error && (
            <>
              <span />
              <span className="small error-text">{engine.error}</span>
            </>
          )}
        </div>
        <button className="btn small" onClick={() => void reload()}>
          <RefreshCw size={14} /> Restart voice engine
        </button>
      </section>

      <section className="card">
        <div className="row-between">
          <h2>Models</h2>
          <span className="small muted">{formatSize(used)} used</span>
        </div>
        <div className="model-list">
          {modelList.map((m) => (
            <ModelRow key={m.key} model={m} allowDelete={!(m.key === settings.model_key && modelList.filter((x) => x.kind === "base" && x.installed).length === 1)} />
          ))}
        </div>
      </section>

      <section className="card">
        <h2>Defaults</h2>
        <div className="settings-grid">
          <label className="field">
            <span>Quality used for generating</span>
            <select value={settings.model_key} onChange={(e) => set({ model_key: e.target.value })}>
              {modelList
                .filter((m) => m.kind === "base")
                .map((m) => (
                  <option key={m.key} value={m.key}>
                    {m.label}
                    {m.installed ? "" : " (not downloaded)"}
                  </option>
                ))}
            </select>
          </label>
          <label className="field">
            <span>Default voice</span>
            <select value={settings.default_voice_id ?? ""} onChange={(e) => set({ default_voice_id: e.target.value || null })}>
              {voices.length === 0 && <option value="">No voices yet</option>}
              {voices.map((v) => (
                <option key={v.id} value={v.id}>
                  {v.name}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Language for new voices</span>
            <select value={settings.language} onChange={(e) => set({ language: e.target.value })}>
              {system.languages.map((l) => (
                <option key={l} value={l}>
                  {l === "Auto" ? "Auto-detect" : l}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Download format</span>
            <select value={settings.output_format} onChange={(e) => set({ output_format: e.target.value as "wav" | "mp3" })}>
              <option value="wav">WAV (best quality)</option>
              <option value="mp3">MP3 (smaller files)</option>
            </select>
          </label>
          <label className="check">
            <input type="checkbox" checked={settings.auto_transcribe} onChange={(e) => set({ auto_transcribe: e.target.checked })} />
            Type out what's said in new samples automatically (needs the transcription model)
          </label>
          <label className="check">
            <input type="checkbox" checked={settings.normalize} onChange={(e) => set({ normalize: e.target.checked })} />
            Even out the volume of generated audio
          </label>
        </div>
      </section>

      <section className="card">
        <h2>Your files</h2>
        <p className="small muted path break">{system.data_dir}</p>
        <div className="row gap wrap">
          <button className="btn small" onClick={() => void openFolder("history")}>
            <FolderOpen size={14} /> Generated audio
          </button>
          <button className="btn small" onClick={() => void openFolder("voices")}>
            <FolderOpen size={14} /> Voices
          </button>
          <button className="btn small" onClick={() => void openFolder("data")}>
            <FolderOpen size={14} /> Everything
          </button>
          {system.platform === "win32" && (
            <button className="btn small" onClick={() => void addShortcut()}>
              <MonitorUp size={14} /> Add desktop shortcut
            </button>
          )}
        </div>
        {system.platform === "darwin" && (
          <p className="small muted">Tip: drag VoiceAICloner.command into the right side of your Dock to start it with one click.</p>
        )}
      </section>

      <section className="card">
        <h2>About</h2>
        <p className="small muted">
          VoiceAICloner {system.version} · powered by Qwen3-TTS{system.fake ? " · demo mode (no real AI)" : ""}
        </p>
        <p className="small muted">Only clone voices you own or have permission to use.</p>
        <div className="row gap wrap">
          <button className="btn small ghost" onClick={() => set({ first_run_complete: false })}>
            <RotateCcw size={14} /> Show the welcome tour again
          </button>
          <button className="btn small danger" onClick={() => setQuitting(true)}>
            <Power size={14} /> Quit VoiceAICloner
          </button>
        </div>
      </section>

      {quitting && (
        <Confirm
          title="Quit VoiceAICloner?"
          message="This stops the app in the background and frees your graphics card memory."
          confirmLabel="Quit"
          onConfirm={() => void quit()}
          onClose={() => setQuitting(false)}
        />
      )}
    </div>
  );
}
