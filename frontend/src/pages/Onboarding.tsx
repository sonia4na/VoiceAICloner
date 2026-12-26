import { useEffect, useState } from "react";
import { ArrowRight, Check, Cpu, Download, Loader2, Play, Sparkles, Square, Wand2 } from "lucide-react";
import { api, formatSize, type Voice } from "../api";
import { DownloadProgress } from "../components/Models";
import { Player } from "../components/Player";
import { VoiceCreator } from "../components/VoiceCreator";
import { useJobRunner } from "../lib/useJob";
import { useApp } from "../store";

type Step = 0 | 1 | 2 | 3;

const STEPS = ["Welcome", "Download", "Your voice", "Try it"];

export function Onboarding() {
  const { system, settings, models, voices, updateSettings, downloadModel, go, toastError } = useApp();
  const [step, setStep] = useState<Step>(0);
  const [choice, setChoice] = useState<string>(() => (system?.device.speed === "slow" ? "base-0.6b" : "base-1.7b"));
  const [whisper, setWhisper] = useState(true);
  const [voice, setVoice] = useState<Voice | null>(null);
  const [started, setStarted] = useState(false);

  useEffect(() => {
    if (!voice && voices.length > 0 && step === 3) setVoice(voices[0]);
  }, [voices, voice, step]);

  if (!system || !settings) return null;

  const finish = async (openVoices = false) => {
    try {
      await updateSettings({ first_run_complete: true });
      go(openVoices ? "voices" : "studio");
    } catch (err) {
      toastError(err);
    }
  };

  const main = models[choice];
  const asr = models["whisper"];
  const mainDone = !!main?.installed;
  const asrBusy = whisper && asr && !asr.installed;

  const startDownloads = async () => {
    setStarted(true);
    if (settings.model_key !== choice) await updateSettings({ model_key: choice });
    if (!main?.installed && !main?.downloading) await downloadModel(choice);
    if (whisper && asr && !asr.installed && !asr.downloading) await downloadModel("whisper");
  };

  const device = system.device;
  const speedText =
    device.speed === "fast"
      ? "Great — your graphics card can create speech faster than real time."
      : device.speed === "ok"
        ? "Good — speech will take about as long as it lasts to create."
        : "No supported graphics card found. It will work, but slowly — the Fast model is recommended.";

  return (
    <div className="onboarding">
      <div className="onboarding-card">
        <div className="steps" aria-label="Setup progress">
          {STEPS.map((label, i) => (
            <div key={label} className={`step ${i === step ? "current" : i < step ? "done" : ""}`}>
              <span className="step-dot">{i < step ? <Check size={12} /> : i + 1}</span>
              <span className="step-label">{label}</span>
            </div>
          ))}
        </div>

        {step === 0 && (
          <div className="onboarding-body center-text">
            <div className="hero-icon">
              <img src="/icon.svg" alt="" width={72} height={72} />
            </div>
            <h1>Welcome to VoiceAICloner</h1>
            <p className="lead">Make any text sound like you — or any voice you have permission to use. Everything stays on this computer.</p>
            <div className={`device-card ${device.speed}`}>
              <Cpu size={20} />
              <div>
                <strong>{device.label}</strong>
                <div className="small">{speedText}</div>
              </div>
            </div>
            <div className="row gap center">
              <button className="btn primary large" onClick={() => setStep(1)}>
                Get started <ArrowRight size={18} />
              </button>
            </div>
          </div>
        )}

        {step === 1 && (
          <div className="onboarding-body">
            <h2>Download the voice model</h2>
            <p className="muted">This is a one-time download. After that, everything works offline.</p>
            <div className="choice-cards">
              {(["base-1.7b", "base-0.6b"] as const).map((key) => {
                const m = models[key];
                if (!m) return null;
                const recommended = key === (device.speed === "slow" ? "base-0.6b" : "base-1.7b");
                return (
                  <button key={key} className={`choice-card ${choice === key ? "selected" : ""}`} onClick={() => setChoice(key)} disabled={started && !m.installed && choice !== key}>
                    <div className="row-between">
                      <strong>{key === "base-1.7b" ? "Best quality" : "Fast"}</strong>
                      {recommended && <span className="badge accent">Recommended</span>}
                    </div>
                    <div className="small muted">{m.description}</div>
                    <div className="small">{m.installed ? <span className="ok-text">✓ Downloaded</span> : formatSize(m.size_mb)}</div>
                  </button>
                );
              })}
            </div>
            {asr && (
              <label className="check">
                <input type="checkbox" checked={whisper || !!asr.installed} disabled={!!asr.installed || started} onChange={(e) => setWhisper(e.target.checked)} />
                <span>
                  Also get automatic transcription ({formatSize(asr.size_mb)}) — types out what you said in your recording for you. <span className="muted">Recommended.</span>
                </span>
              </label>
            )}
            {started && main && (main.downloading || main.installed || main.error) && (
              <div className="download-block">
                <div className="small">
                  <strong>{main.label}</strong> {main.installed && <span className="ok-text">✓ Ready</span>}
                </div>
                {main.downloading && <DownloadProgress model={main} />}
                {main.error && <div className="small error-text">{main.error}</div>}
              </div>
            )}
            {started && whisper && asr && (asr.downloading || asr.installed || asr.error) && (
              <div className="download-block">
                <div className="small">
                  <strong>{asr.label}</strong> {asr.installed && <span className="ok-text">✓ Ready</span>}
                </div>
                {asr.downloading && <DownloadProgress model={asr} />}
                {asr.error && <div className="small error-text">{asr.error}</div>}
              </div>
            )}
            <div className="row gap row-end">
              {!mainDone && !main?.downloading && (
                <button className="btn primary large" onClick={() => void startDownloads()}>
                  <Download size={18} /> {main?.error ? "Try again" : "Download"}
                </button>
              )}
              {!mainDone && main?.downloading && (
                <span className="muted small">
                  <Loader2 className="spin" size={14} /> Downloading — you can keep this window open and grab a coffee.
                </span>
              )}
              {mainDone && (
                <button
                  className="btn primary large"
                  onClick={() => {
                    if (settings.model_key !== choice) void updateSettings({ model_key: choice });
                    if (whisper && asr && !asr.installed && !asr.downloading) void downloadModel("whisper");
                    setStep(voices.length ? 3 : 2);
                  }}
                >
                  Next <ArrowRight size={18} />
                </button>
              )}
            </div>
            {mainDone && asrBusy && asr.downloading && <p className="small muted">Transcription is still downloading in the background — you can continue.</p>}
          </div>
        )}

        {step === 2 && (
          <div className="onboarding-body">
            <h2>Create your voice</h2>
            <p className="muted">Record yourself reading a short text (about 15 seconds), or upload a clip.</p>
            <VoiceCreator
              allowDesign={!!models["design-1.7b"]?.installed}
              defaultName="My voice"
              onCreated={(v) => {
                setVoice(v);
                setStep(3);
              }}
            />
          </div>
        )}

        {step === 3 && voice && <TryIt voice={voice} onFinish={() => void finish()} />}

        <div className="onboarding-foot">
          {step > 0 && step < 3 && (
            <button className="btn ghost small" onClick={() => setStep((s) => (s - 1) as Step)}>
              Back
            </button>
          )}
          <div className="grow" />
          {step < 3 && (
            <button className="btn ghost small" onClick={() => void finish(step === 2)}>
              Skip setup
            </button>
          )}
        </div>
      </div>
    </div>
  );
}

function TryIt({ voice, onFinish }: { voice: Voice; onFinish: () => void }) {
  const { toastError } = useApp();
  const runner = useJobRunner();
  const [text, setText] = useState("Hello! This is my brand new AI voice. Pretty cool, right?");
  const { running, item, error } = runner.state;

  useEffect(() => {
    if (error) toastError(new Error(error));
  }, [error, toastError]);

  const speak = () => {
    void runner.run(() => api.post<{ id: string }>("/generate", { voice_id: voice.id, text })).catch(toastError);
  };

  return (
    <div className="onboarding-body">
      <h2>
        <Sparkles size={22} /> Your voice is ready
      </h2>
      <p className="muted">Type anything and hear “{voice.name}” say it. The first time takes a little longer while the model loads.</p>
      <div className="row gap">
        <input className="grow large-input" value={text} onChange={(e) => setText(e.target.value)} maxLength={300} onKeyDown={(e) => e.key === "Enter" && !running && text.trim() && speak()} />
        {running ? (
          <button className="btn large" onClick={() => void runner.cancel()}>
            <Square size={18} /> Stop
          </button>
        ) : (
          <button className="btn primary large" onClick={speak} disabled={!text.trim()}>
            <Play size={18} /> Speak
          </button>
        )}
      </div>
      {running && (
        <p className="small muted">
          <Loader2 className="spin" size={14} /> {runner.state.status || "Generating…"}
        </p>
      )}
      {item && !running && <Player src={`/api/history/${item.id}/audio.wav`} peaks={item.peaks} duration={item.duration} />}
      <div className="row gap row-end">
        <button className={`btn large ${item ? "primary" : ""}`} onClick={onFinish}>
          <Wand2 size={18} /> Open the Studio
        </button>
      </div>
    </div>
  );
}
