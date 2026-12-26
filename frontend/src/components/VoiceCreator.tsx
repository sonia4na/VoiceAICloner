import { useEffect, useMemo, useRef, useState } from "react";
import { AlertTriangle, ArrowLeft, CheckCircle2, FileAudio, Loader2, Mic, Pause, Play, RefreshCw, Sparkles, Square, Upload, Wand2, XCircle } from "lucide-react";
import { api, formatDuration, type QualityReport, type Voice } from "../api";
import { audioContext, computePeaks, decodeToMono, encodeWav, Recorder, SR, speechBounds } from "../lib/audio";
import { useJobRunner } from "../lib/useJob";
import { useApp } from "../store";
import { NeedsModel } from "./Models";
import { Player } from "./Player";
import { Waveform } from "./Waveform";

const SCRIPTS = [
  "Every morning I make a cup of coffee, open the window, and listen to the city waking up. Some days are quiet, others are loud and busy — but honestly, I love both.",
  "Could you believe it? We missed the last train by thirty seconds! So we walked home under the stars, laughing the whole way.",
  "Here's a quick tip: when you're learning something new, explain it out loud. If it sounds clear to you, it will probably make sense to everyone else too.",
  "My grandmother kept a little notebook of recipes. Lemon cake, spicy soup, and a strange green jam that nobody ever dared to try.",
  "Welcome back, everyone! Today we're going to look at three simple ideas that can make your week calmer, happier, and a lot more productive.",
  "The weather changed so quickly. One minute there was bright sunshine; the next, heavy rain was drumming on the roof like a thousand tiny fingers.",
];

const IDEAL_MIN = 8;
const IDEAL_MAX = 20;
const AUTO_STOP = 30;

type Source = "record" | "upload" | "design";

interface Captured {
  samples: Float32Array;
  script: string | null;
  source: "recording" | "upload";
}

interface Props {
  onCreated: (voice: Voice) => void;
  addStyleTo?: Voice;
  allowDesign?: boolean;
  defaultName?: string;
}

export function VoiceCreator({ onCreated, addStyleTo, allowDesign = true, defaultName }: Props) {
  const [tab, setTab] = useState<Source>("record");
  const [captured, setCaptured] = useState<Captured | null>(null);

  if (captured) {
    return <ReviewPanel captured={captured} onBack={() => setCaptured(null)} onSaved={onCreated} addStyleTo={addStyleTo} defaultName={defaultName} />;
  }

  return (
    <div className="creator">
      <div className="tabs" role="tablist">
        <button role="tab" aria-selected={tab === "record"} className={tab === "record" ? "active" : ""} onClick={() => setTab("record")}>
          <Mic size={16} /> Record
        </button>
        <button role="tab" aria-selected={tab === "upload"} className={tab === "upload" ? "active" : ""} onClick={() => setTab("upload")}>
          <Upload size={16} /> Upload a file
        </button>
        {allowDesign && !addStyleTo && (
          <button role="tab" aria-selected={tab === "design"} className={tab === "design" ? "active" : ""} onClick={() => setTab("design")}>
            <Sparkles size={16} /> Describe a voice
          </button>
        )}
      </div>
      {tab === "record" && <RecordPanel onDone={(samples, script) => setCaptured({ samples, script, source: "recording" })} />}
      {tab === "upload" && <UploadPanel onDone={(samples) => setCaptured({ samples, script: null, source: "upload" })} />}
      {tab === "design" && <DesignPanel onCreated={onCreated} />}
    </div>
  );
}

function RecordPanel({ onDone }: { onDone: (samples: Float32Array, script: string | null) => void }) {
  const recRef = useRef<Recorder | null>(null);
  const [mics, setMics] = useState<MediaDeviceInfo[]>([]);
  const [micId, setMicId] = useState<string>("");
  const [ready, setReady] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [level, setLevel] = useState(-100);
  const [phase, setPhase] = useState<"idle" | "countdown" | "recording">("idle");
  const [count, setCount] = useState(3);
  const [seconds, setSeconds] = useState(0);
  const [scriptIdx, setScriptIdx] = useState(() => Math.floor(Math.random() * SCRIPTS.length));
  const [freeSpeech, setFreeSpeech] = useState(false);
  const levelHold = useRef(-100);

  useEffect(() => {
    const rec = new Recorder();
    recRef.current = rec;
    let cancelled = false;
    setReady(false);
    rec
      .open(micId || undefined)
      .then(async () => {
        if (cancelled) return;
        setReady(true);
        setError(null);
        setMics(await Recorder.microphones());
      })
      .catch((err: Error) => {
        if (cancelled) return;
        setError(
          err.name === "NotAllowedError"
            ? "Microphone access was blocked. Click the lock/site-settings icon in the address bar (or the camera icon), allow the microphone, then try again."
            : err.name === "NotFoundError"
              ? "No microphone found. Plug one in, or upload a recording instead."
              : `Couldn't open the microphone: ${err.message}`,
        );
      });
    return () => {
      cancelled = true;
      rec.close();
    };
  }, [micId]);

  useEffect(() => {
    let raf = 0;
    const tick = () => {
      const rec = recRef.current;
      if (rec?.isOpen) {
        const l = rec.level();
        levelHold.current = Math.max(l, levelHold.current - 1.2);
        setLevel(levelHold.current);
        if (phase === "recording") {
          const s = rec.seconds;
          setSeconds(s);
          if (s >= AUTO_STOP) void stop();
        }
      }
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [phase]);

  const begin = () => {
    setPhase("countdown");
    setCount(3);
    let n = 3;
    const iv = window.setInterval(() => {
      n -= 1;
      if (n <= 0) {
        window.clearInterval(iv);
        recRef.current?.start();
        setSeconds(0);
        setPhase("recording");
      } else setCount(n);
    }, 800);
  };

  const stop = async () => {
    const rec = recRef.current;
    if (!rec) return;
    setPhase("idle");
    const samples = await rec.stop();
    if (samples.length < SR * 2) {
      setError("That was too short — record at least 8 seconds of speech.");
      return;
    }
    setError(null);
    onDone(samples, freeSpeech ? null : SCRIPTS[scriptIdx]);
  };

  const meterPct = Math.min(100, Math.max(0, ((level + 60) / 60) * 100));
  const levelHint = !ready ? "" : level < -50 ? "Say something to test your microphone" : level < -38 ? "A bit quiet — move closer or speak up" : level > -4 ? "Too loud — move back a little" : "Sounds good";
  const zone = seconds < IDEAL_MIN ? "short" : seconds <= IDEAL_MAX ? "ideal" : "long";

  return (
    <div className="record-panel">
      {error && (
        <div className="callout bad">
          <AlertTriangle size={18} />
          <span>{error}</span>
        </div>
      )}
      <div className="row gap">
        <label className="field grow">
          <span>Microphone</span>
          <select value={micId} onChange={(e) => setMicId(e.target.value)} disabled={phase !== "idle"}>
            <option value="">System default</option>
            {mics
              .filter((m) => m.deviceId && m.deviceId !== "default")
              .map((m) => (
                <option key={m.deviceId} value={m.deviceId}>
                  {m.label || "Microphone"}
                </option>
              ))}
          </select>
        </label>
        <div className="field grow">
          <span>Level</span>
          <div className="meter" aria-label="Microphone level">
            <div className={`meter-fill ${level > -4 ? "hot" : level < -38 ? "low" : ""}`} style={{ width: `${meterPct}%` }} />
          </div>
          <span className="small muted">{levelHint}</span>
        </div>
      </div>

      <div className={`script-card ${freeSpeech ? "free" : ""}`}>
        {freeSpeech ? (
          <p className="muted">Talk naturally about anything — your day, a favourite place, a story. Speak the way you want the voice to sound.</p>
        ) : (
          <p className="script-text">{SCRIPTS[scriptIdx]}</p>
        )}
        <div className="row-between">
          <label className="check">
            <input type="checkbox" checked={freeSpeech} onChange={(e) => setFreeSpeech(e.target.checked)} /> I'll speak freely
          </label>
          {!freeSpeech && (
            <button className="btn ghost small" onClick={() => setScriptIdx((i) => (i + 1) % SCRIPTS.length)} disabled={phase !== "idle"}>
              <RefreshCw size={14} /> Another text
            </button>
          )}
        </div>
      </div>

      <div className="record-controls">
        {phase === "idle" && (
          <button className="record-btn" onClick={begin} disabled={!ready} aria-label="Start recording">
            <Mic size={28} />
          </button>
        )}
        {phase === "countdown" && <div className="countdown">{count}</div>}
        {phase === "recording" && (
          <button className="record-btn recording" onClick={() => void stop()} aria-label="Stop recording">
            <Square size={24} />
          </button>
        )}
        <div className="record-timer">
          {phase === "recording" ? (
            <>
              <div className="timer-bar">
                <div className={`timer-fill ${zone}`} style={{ width: `${(seconds / AUTO_STOP) * 100}%` }} />
                <div className="timer-zone" style={{ left: `${(IDEAL_MIN / AUTO_STOP) * 100}%`, width: `${((IDEAL_MAX - IDEAL_MIN) / AUTO_STOP) * 100}%` }} />
              </div>
              <div className="small row-between">
                <span className="mono">{formatDuration(seconds)}</span>
                <span className={zone === "ideal" ? "ok-text" : "muted"}>
                  {zone === "short" ? "Keep going…" : zone === "ideal" ? "Great — stop whenever you're ready" : "That's plenty — press stop"}
                </span>
              </div>
            </>
          ) : (
            <p className="muted small">
              {phase === "countdown" ? "Get ready…" : "Press the button, wait for the countdown, then read the text above. 10–20 seconds is ideal."}
            </p>
          )}
        </div>
      </div>
      <details className="tips">
        <summary>Tips for a great result</summary>
        <ul>
          <li>Use a quiet room — no music, TV or fans.</li>
          <li>Keep the microphone about a hand's width (15–30 cm) from your mouth.</li>
          <li>Speak naturally, the way you want the cloned voice to sound.</li>
          <li>Headset and USB microphones usually sound better than laptop microphones.</li>
        </ul>
      </details>
    </div>
  );
}

function UploadPanel({ onDone }: { onDone: (samples: Float32Array) => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [over, setOver] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  const handle = async (file: File | undefined) => {
    if (!file) return;
    setBusy(true);
    setError(null);
    try {
      const samples = await decodeToMono(await file.arrayBuffer());
      if (samples.length < SR * 2) throw new Error("That recording is too short — use at least 8 seconds of speech.");
      onDone(samples);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="upload-panel">
      <div
        className={`dropzone ${over ? "over" : ""}`}
        onDragOver={(e) => {
          e.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => {
          e.preventDefault();
          setOver(false);
          void handle(e.dataTransfer.files[0]);
        }}
        onClick={() => inputRef.current?.click()}
        role="button"
        tabIndex={0}
      >
        {busy ? <Loader2 className="spin" size={32} /> : <FileAudio size={32} />}
        <strong>{busy ? "Reading audio…" : "Drop an audio file here, or click to choose"}</strong>
        <span className="small muted">WAV, MP3, M4A, OGG, FLAC or a video file. You'll pick the best 10–20 seconds next.</span>
        <input ref={inputRef} type="file" accept="audio/*,video/*,.m4a,.flac,.ogg,.opus" hidden onChange={(e) => void handle(e.target.files?.[0])} />
      </div>
      {error && (
        <div className="callout bad">
          <AlertTriangle size={18} />
          <span>{error}</span>
        </div>
      )}
      <p className="small muted">Use a clip with just one person speaking, without music or background noise.</p>
    </div>
  );
}

function StatusIcon({ status }: { status: string }) {
  if (status === "ok") return <CheckCircle2 size={16} className="ok-text" />;
  if (status === "warn") return <AlertTriangle size={16} className="warn-text" />;
  return <XCircle size={16} className="bad-text" />;
}

function ReviewPanel({ captured, onBack, onSaved, addStyleTo, defaultName }: { captured: Captured; onBack: () => void; onSaved: (v: Voice) => void; addStyleTo?: Voice; defaultName?: string }) {
  const { models, settings, system, voices, refreshVoices, toastError } = useApp();
  const { samples } = captured;
  const total = samples.length / SR;
  const initial = useMemo<[number, number]>(() => {
    const [s, e] = speechBounds(samples);
    let end = e;
    if ((e - s) / SR > 25) end = s + IDEAL_MAX * SR;
    return [s / samples.length, end / samples.length];
  }, [samples]);
  const [selection, setSelection] = useState<[number, number]>(initial);
  const [report, setReport] = useState<QualityReport | null>(null);
  const [transcript, setTranscript] = useState(captured.script ?? "");
  const [transcribing, setTranscribing] = useState(false);
  const [transcribedSel, setTranscribedSel] = useState<[number, number] | null>(null);
  const [language, setLanguage] = useState(addStyleTo?.language ?? settings?.language ?? "Auto");
  const [name, setName] = useState(defaultName ?? (voices.length ? `My voice ${voices.length + 1}` : "My voice"));
  const [label, setLabel] = useState("Sample " + ((addStyleTo?.styles.length ?? 0) + 1));
  const [consent, setConsent] = useState(false);
  const [saving, setSaving] = useState(false);
  const [playing, setPlaying] = useState(false);
  const srcRef = useRef<AudioBufferSourceNode | null>(null);
  const peaks = useMemo(() => computePeaks(samples, 600), [samples]);
  const whisper = models["whisper"];
  const canTranscribe = !!whisper?.installed;

  const slice = () => samples.slice(Math.floor(selection[0] * samples.length), Math.ceil(selection[1] * samples.length));
  const selSeconds = (selection[1] - selection[0]) * total;

  useEffect(() => {
    const t = window.setTimeout(async () => {
      try {
        const fd = new FormData();
        fd.append("audio", encodeWav(slice()), "clip.wav");
        setReport(await api.post<QualityReport>("/audio/analyze", fd));
      } catch {
        setReport(null);
      }
    }, 350);
    return () => window.clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selection]);

  const transcribe = async () => {
    setTranscribing(true);
    try {
      const fd = new FormData();
      fd.append("audio", encodeWav(slice()), "clip.wav");
      fd.append("language", language);
      const res = await api.post<{ text: string; language: string }>("/transcribe", fd);
      setTranscript(res.text);
      if (language === "Auto" && res.language && res.language !== "Auto") setLanguage(res.language);
      setTranscribedSel(selection);
    } catch (err) {
      toastError(err);
    } finally {
      setTranscribing(false);
    }
  };

  useEffect(() => {
    if (canTranscribe && settings?.auto_transcribe && !captured.script) void transcribe();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [canTranscribe]);

  useEffect(() => () => srcRef.current?.stop(), []);

  const togglePlay = () => {
    if (playing) {
      srcRef.current?.stop();
      return;
    }
    const ctx = audioContext();
    void ctx.resume();
    const data = slice();
    const buf = ctx.createBuffer(1, data.length, SR);
    buf.copyToChannel(data, 0);
    const src = ctx.createBufferSource();
    src.buffer = buf;
    src.connect(ctx.destination);
    src.onended = () => setPlaying(false);
    src.start();
    srcRef.current = src;
    setPlaying(true);
  };

  const save = async () => {
    setSaving(true);
    try {
      const fd = new FormData();
      fd.append("audio", encodeWav(slice()), "sample.wav");
      fd.append("ref_text", transcript.trim());
      fd.append("consent", String(consent));
      let voice: Voice;
      if (addStyleTo) {
        fd.append("label", label);
        voice = await api.post<Voice>(`/voices/${addStyleTo.id}/styles`, fd);
      } else {
        fd.append("name", name.trim() || "My voice");
        fd.append("language", language);
        voice = await api.post<Voice>("/voices", fd);
      }
      await refreshVoices();
      onSaved(voice);
    } catch (err) {
      toastError(err);
    } finally {
      setSaving(false);
    }
  };

  const selectionChanged = transcribedSel && (Math.abs(transcribedSel[0] - selection[0]) > 0.005 || Math.abs(transcribedSel[1] - selection[1]) > 0.005);
  const blocked = report?.checks.some((c) => c.key === "duration" && c.status === "bad");

  return (
    <div className="review">
      <button className="btn ghost small" onClick={onBack}>
        <ArrowLeft size={14} /> Record or choose again
      </button>

      <section>
        <div className="row-between">
          <h3>1. Pick the part to use</h3>
          <span className="small muted">
            {formatDuration(selSeconds)} selected{selSeconds > 25 ? " — shorter (10–20 s) usually works better" : ""}
          </span>
        </div>
        <div className="row gap center">
          <button className="play-btn" onClick={togglePlay} aria-label={playing ? "Stop" : "Play selection"}>
            {playing ? <Pause size={18} /> : <Play size={18} />}
          </button>
          <div className="grow">
            <Waveform peaks={peaks} selection={selection} onSelection={setSelection} height={72} ariaLabel="Drag the handles to choose the part to keep" />
          </div>
        </div>
        <p className="small muted">Drag the edges to keep only clean speech from one person.</p>
      </section>

      <section>
        <h3>2. Quality check</h3>
        {report ? (
          <div className="checks">
            {report.checks.map((c) => (
              <div key={c.key} className={`check-chip ${c.status}`} title={c.message}>
                <StatusIcon status={c.status} />
                <div>
                  <strong>{c.label}</strong>
                  <div className="small">{c.message}</div>
                </div>
              </div>
            ))}
          </div>
        ) : (
          <div className="small muted">
            <Loader2 className="spin" size={14} /> Checking…
          </div>
        )}
      </section>

      <section>
        <div className="row-between">
          <h3>3. What is said in the clip</h3>
          {canTranscribe ? (
            <button className="btn ghost small" onClick={() => void transcribe()} disabled={transcribing}>
              {transcribing ? <Loader2 className="spin" size={14} /> : <Wand2 size={14} />} {selectionChanged ? "Re-transcribe selection" : "Auto-transcribe"}
            </button>
          ) : null}
        </div>
        <textarea
          className="transcript"
          value={transcript}
          onChange={(e) => setTranscript(e.target.value)}
          placeholder={transcribing ? "Listening…" : "Type exactly the words spoken in the selected part."}
          rows={3}
          disabled={transcribing}
        />
        <p className="small muted">
          {captured.script && !transcribedSel
            ? "Filled in from the text you read. If you skipped or changed any words, fix them here — it must match exactly."
            : "It must match the audio exactly — fix any mistakes."}
        </p>
        {!canTranscribe && !captured.script && (
          <NeedsModel modelKey="whisper">Want this typed for you automatically?</NeedsModel>
        )}
      </section>

      <section className="row gap wrap">
        {addStyleTo ? (
          <label className="field grow">
            <span>Sample name</span>
            <input value={label} onChange={(e) => setLabel(e.target.value)} placeholder="e.g. Calm, Excited, Whisper" />
          </label>
        ) : (
          <>
            <label className="field grow">
              <span>Voice name</span>
              <input value={name} onChange={(e) => setName(e.target.value)} maxLength={60} />
            </label>
            <label className="field">
              <span>Language</span>
              <select value={language} onChange={(e) => setLanguage(e.target.value)}>
                {(system?.languages ?? ["Auto"]).map((l) => (
                  <option key={l}>{l}</option>
                ))}
              </select>
            </label>
          </>
        )}
      </section>

      <label className="check consent">
        <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
        This is my own voice, or I have permission from the person to clone it.
      </label>

      <div className="row-end">
        <button className="btn primary large" disabled={saving || !consent || !transcript.trim() || transcribing || !!blocked} onClick={() => void save()}>
          {saving ? <Loader2 className="spin" size={18} /> : <CheckCircle2 size={18} />} {addStyleTo ? "Add sample" : "Save voice"}
        </button>
      </div>
    </div>
  );
}

const DESIGN_EXAMPLES = [
  { label: "Calm narrator", text: "A warm, calm female narrator in her thirties with a gentle, friendly tone." },
  { label: "Sports commentator", text: "An energetic young male sports commentator, fast and excited." },
  { label: "Storyteller", text: "A deep, slow, gravelly old man telling a bedtime story." },
  { label: "Customer support", text: "A cheerful, bright customer-support voice, clear and professional." },
];

function DesignPanel({ onCreated }: { onCreated: (v: Voice) => void }) {
  const { models, system, refreshVoices, toastError } = useApp();
  const runner = useJobRunner();
  const [instruct, setInstruct] = useState("");
  const [text, setText] = useState("Hello! This is a preview of a brand new voice. I hope you like how it sounds.");
  const [language, setLanguage] = useState("English");
  const [name, setName] = useState("");
  const [saving, setSaving] = useState(false);
  const installed = models["design-1.7b"]?.installed;
  const preview = runner.state.preview;

  const generate = () => {
    void runner
      .run(() => api.post<{ id: string }>("/design", { instruct, text, language }))
      .catch((err) => toastError(err));
  };

  const save = async () => {
    if (!preview) return;
    setSaving(true);
    try {
      const voice = await api.post<Voice>("/voices/from-design", { preview_id: preview.id, name: name.trim() || "Designed voice", language });
      await refreshVoices();
      onCreated(voice);
    } catch (err) {
      toastError(err);
    } finally {
      setSaving(false);
    }
  };

  if (!installed) {
    return (
      <div className="design-panel">
        <p className="muted">Describe a voice in words and the AI invents it — no recording needed. You can then use it like any other voice.</p>
        <NeedsModel modelKey="design-1.7b">Voice design needs its own model</NeedsModel>
      </div>
    );
  }

  return (
    <div className="design-panel">
      <label className="field">
        <span>Describe the voice</span>
        <textarea rows={3} value={instruct} onChange={(e) => setInstruct(e.target.value)} placeholder="e.g. A warm, calm female narrator in her thirties…" maxLength={500} />
      </label>
      <div className="chips">
        {DESIGN_EXAMPLES.map((ex) => (
          <button key={ex.label} className="chip-btn" title={ex.text} onClick={() => setInstruct(ex.text)}>
            {ex.label}
          </button>
        ))}
      </div>
      <div className="row gap wrap">
        <label className="field grow">
          <span>Preview sentence</span>
          <input value={text} onChange={(e) => setText(e.target.value)} maxLength={300} />
        </label>
        <label className="field">
          <span>Language</span>
          <select value={language} onChange={(e) => setLanguage(e.target.value)}>
            {(system?.languages ?? []).filter((l) => l !== "Auto").map((l) => (
              <option key={l}>{l}</option>
            ))}
          </select>
        </label>
      </div>
      <div className="row gap">
        {runner.state.running ? (
          <button className="btn" onClick={() => void runner.cancel()}>
            <Square size={16} /> Stop
          </button>
        ) : (
          <button className="btn primary" disabled={!instruct.trim() || !text.trim()} onClick={generate}>
            <Sparkles size={16} /> {preview ? "Try again" : "Create preview"}
          </button>
        )}
        {runner.state.running && (
          <span className="small muted">
            <Loader2 className="spin" size={14} /> {runner.state.status}
          </span>
        )}
      </div>
      {runner.state.error && <div className="callout bad">{runner.state.error}</div>}
      {preview && !runner.state.running && (
        <div className="design-result card">
          <Player src={`/api/design/${preview.id}/audio`} peaks={runner.state.peaks} duration={preview.duration} />
          <div className="row gap">
            <input className="grow" placeholder="Name this voice" value={name} onChange={(e) => setName(e.target.value)} maxLength={60} />
            <button className="btn primary" onClick={() => void save()} disabled={saving}>
              {saving ? <Loader2 className="spin" size={16} /> : <CheckCircle2 size={16} />} Save voice
            </button>
          </div>
          <p className="small muted">Not quite right? Change the description and try again — every preview is different.</p>
        </div>
      )}
    </div>
  );
}
