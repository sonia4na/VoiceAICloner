import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ChevronDown,
  Dices,
  Download,
  Loader2,
  Mic,
  PauseCircle,
  Plus,
  RotateCcw,
  SlidersHorizontal,
  Square,
  Wand2,
  X,
} from "lucide-react";
import { api, ApiError, formatDuration, type HistoryItem, type Segment, type Settings, type Voice } from "../api";
import { Modal } from "../components/Modal";
import { NeedsModel } from "../components/Models";
import { Player, type PlayerHandle } from "../components/Player";
import { Waveform } from "../components/Waveform";
import { useJobRunner } from "../lib/useJob";
import { isModelMissing, useApp } from "../store";
import { usePeaks, VoiceAvatar } from "./Voices";

const DRAFT_KEY = "vac.draft";
const CJK = /[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uff00-\uffef]/g;
const PAUSE_TAG = /\[\s*pause(?:\s+(\d+(?:\.\d+)?)\s*(ms|s|sec|secs|seconds?)?)?\s*\]/gi;

function estimateSeconds(text: string): number {
  let pauses = 0;
  const plain = text.replace(PAUSE_TAG, (_m, v: string | undefined, unit: string | undefined) => {
    pauses += v === undefined ? 1 : unit?.toLowerCase() === "ms" ? Number(v) / 1000 : Number(v);
    return " ";
  });
  const cjk = (plain.match(CJK) ?? []).length;
  return (plain.length - cjk) / 14 + cjk / 4.5 + pauses;
}

function segmentMarks(item: HistoryItem): number[] {
  const segs = item.segments;
  if (!segs || segs.length < 2 || !item.duration) return [];
  let t = (item.lead_ms ?? 0) / 1000;
  const marks: number[] = [];
  segs.forEach((s, i) => {
    t += s.takes[s.active]?.duration ?? 0;
    if (i < segs.length - 1) {
      marks.push((t + s.pause_after_ms / 2000) / item.duration);
      t += s.pause_after_ms / 1000;
    }
  });
  return marks;
}

function isTyping(el: EventTarget | null): boolean {
  const t = el as HTMLElement | null;
  return !!t && (t.tagName === "TEXTAREA" || t.tagName === "INPUT" || t.tagName === "SELECT" || t.isContentEditable);
}

export function StudioPage() {
  const { voices, voicesLoaded, settings, system, models, go, route, studioRequest, bumpHistory, toastError } = useApp();
  const runner = useJobRunner();
  const [text, setText] = useState(() => localStorage.getItem(DRAFT_KEY) ?? "");
  const [voiceId, setVoiceId] = useState<string | null>(null);
  const [styleId, setStyleId] = useState<string | null>(null);
  const [language, setLanguage] = useState<string>("");
  const [showAdvanced, setShowAdvanced] = useState(() => localStorage.getItem("vac.advanced") === "1");
  const [seed, setSeed] = useState<number | null>(null);
  const [instruct, setInstruct] = useState("");
  const [item, setItem] = useState<HistoryItem | null>(null);
  const [missing, setMissing] = useState<string | null>(null);
  const [editing, setEditing] = useState<number | null>(null);
  const textRef = useRef<HTMLTextAreaElement>(null);
  const playerRef = useRef<PlayerHandle>(null);
  const downloadRef = useRef<HTMLAnchorElement>(null);
  const handled = useRef(0);

  const voice = voices.find((v) => v.id === voiceId) ?? null;
  const { running } = runner.state;

  useEffect(() => {
    if (!voicesLoaded || !settings) return;
    if (voiceId && voices.some((v) => v.id === voiceId)) return;
    const pick =
      voices.find((v) => v.id === settings.last_voice_id) ?? voices.find((v) => v.id === settings.default_voice_id) ?? voices[0] ?? null;
    setVoiceId(pick?.id ?? null);
  }, [voices, voicesLoaded, settings, voiceId]);

  useEffect(() => {
    if (voice && !voice.styles.some((s) => s.id === styleId)) setStyleId(voice.default_style_id);
  }, [voice, styleId]);

  useEffect(() => {
    const t = window.setTimeout(() => localStorage.setItem(DRAFT_KEY, text), 300);
    return () => window.clearTimeout(t);
  }, [text]);

  useEffect(() => {
    localStorage.setItem("vac.advanced", showAdvanced ? "1" : "0");
  }, [showAdvanced]);

  useEffect(() => {
    if (runner.state.item) {
      setItem(runner.state.item);
      bumpHistory();
    }
  }, [runner.state.item, bumpHistory]);

  // Stopping a generation brings back whatever was on screen before it started.
  const previousItem = useRef<HistoryItem | null>(null);
  useEffect(() => {
    if (runner.state.cancelled && previousItem.current) {
      setItem(previousItem.current);
      previousItem.current = null;
    }
  }, [runner.state.cancelled]);

  useEffect(() => {
    if (!studioRequest || studioRequest.nonce === handled.current) return;
    handled.current = studioRequest.nonce;
    if (studioRequest.voiceId) setVoiceId(studioRequest.voiceId);
    if (studioRequest.text !== undefined) setText(studioRequest.text);
    if (studioRequest.item) {
      const it = studioRequest.item;
      setText(it.text);
      setVoiceId(it.voice_id);
      if (it.style_id) setStyleId(it.style_id);
      runner.reset();
      api
        .get<HistoryItem>(`/history/${it.id}`)
        .then(setItem)
        .catch(() => setItem(null));
    }
    window.setTimeout(() => textRef.current?.focus(), 50);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [studioRequest]);

  const modelKey = settings?.model_key ?? "base-1.7b";
  const modelReady = !!models[modelKey]?.installed;
  const seconds = useMemo(() => estimateSeconds(text), [text]);
  const canGenerate = !!voice && text.trim().length > 0 && !running;

  const generate = useCallback(
    (opts: { newSeed?: boolean } = {}) => {
      if (!voice || !text.trim()) return;
      setMissing(null);
      previousItem.current = item;
      setItem(null);
      const useSeed = opts.newSeed ? null : seed;
      void runner
        .run(() =>
          api.post<{ id: string }>("/generate", {
            voice_id: voice.id,
            style_id: styleId,
            text,
            language: language || null,
            seed: useSeed,
            instruct: instruct.trim() || null,
          }),
        )
        .catch((err) => {
          if (isModelMissing(err)) setMissing((err as ApiError).modelKey ?? modelKey);
          else toastError(err);
        });
    },
    [voice, text, styleId, language, seed, instruct, runner, modelKey, toastError, item],
  );

  const stop = useCallback(() => {
    if (running) void runner.cancel();
    else runner.stopPlayback();
  }, [running, runner]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (route !== "studio") return;
      if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
        e.preventDefault();
        if (canGenerate) generate();
      } else if (e.key === "Escape" && (running || runner.state.livePlaying)) {
        stop();
      } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
        if (item) {
          e.preventDefault();
          downloadRef.current?.click();
        }
      } else if (e.key === " " && !isTyping(e.target) && item && !document.querySelector(".modal")) {
        e.preventDefault();
        playerRef.current?.toggle();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [route, canGenerate, generate, running, runner.state.livePlaying, stop, item]);

  const insertPause = () => {
    const el = textRef.current;
    const tag = " [pause 1s] ";
    if (!el) {
      setText((t) => t + tag);
      return;
    }
    const start = el.selectionStart;
    const end = el.selectionEnd;
    const next = text.slice(0, start) + tag + text.slice(end);
    setText(next);
    window.requestAnimationFrame(() => {
      el.focus();
      el.selectionStart = el.selectionEnd = start + tag.length;
    });
  };

  if (voicesLoaded && voices.length === 0) {
    return (
      <div className="page">
        <div className="empty-hero">
          <div className="empty-icon">
            <Mic size={36} />
          </div>
          <h2>First, create a voice</h2>
          <p className="muted">Record about 15 seconds of speech (or upload a clip) and you'll be able to make it say anything.</p>
          <button className="btn primary large" onClick={() => go("voices")}>
            <Plus size={18} /> Create a voice
          </button>
        </div>
      </div>
    );
  }

  const fmt = settings?.output_format ?? "wav";
  const downloadHref = item ? (fmt === "mp3" ? `/api/history/${item.id}/audio.mp3` : `/api/history/${item.id}/audio.wav?download=1`) : "#";
  const audioSrc = item ? `/api/history/${item.id}/audio.wav?v=${encodeURIComponent(item.updated_at ?? item.created_at)}` : "";
  const segments = runner.state.segments;
  const doneCount = segments.filter((s) => s.status === "done").length;

  return (
    <div className="page studio">
      <div className="studio-bar">
        <VoicePicker voices={voices} value={voiceId} onChange={setVoiceId} />
        {voice && voice.styles.length > 1 && (
          <label className="field inline">
            <span>Sample</span>
            <select value={styleId ?? ""} onChange={(e) => setStyleId(e.target.value)}>
              {voice.styles.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.label}
                </option>
              ))}
            </select>
          </label>
        )}
        <label className="field inline">
          <span>Language</span>
          <select value={language} onChange={(e) => setLanguage(e.target.value)}>
            <option value="">{voice && voice.language !== "Auto" ? `${voice.language} (voice default)` : "Auto-detect"}</option>
            {(system?.languages ?? []).filter((l) => l !== "Auto").map((l) => (
              <option key={l} value={l}>
                {l}
              </option>
            ))}
          </select>
        </label>
        <div className="grow" />
        <button className={`btn ghost ${showAdvanced ? "active" : ""}`} onClick={() => setShowAdvanced((s) => !s)} aria-expanded={showAdvanced}>
          <SlidersHorizontal size={16} /> Fine-tune
        </button>
      </div>

      {showAdvanced && settings && (
        <AdvancedPanel seed={seed} setSeed={setSeed} instruct={instruct} setInstruct={setInstruct} lastSeed={item?.seed ?? runner.state.seed} onClose={() => setShowAdvanced(false)} />
      )}

      <div className="editor card">
        <textarea
          ref={textRef}
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="Type or paste anything you want the voice to say…&#10;&#10;Tip: leave an empty line between paragraphs for a longer pause, or add [pause 2s] anywhere."
          spellCheck
          maxLength={50000}
        />
        <div className="editor-foot">
          <button className="btn ghost small" onClick={insertPause} title="Insert a 1-second pause at the cursor">
            <PauseCircle size={14} /> Pause
          </button>
          {text && (
            <button className="btn ghost small" onClick={() => setText("")} title="Clear the text">
              <X size={14} /> Clear
            </button>
          )}
          <div className="grow" />
          <span className="small muted">
            {text.length.toLocaleString()} characters{text.trim() ? ` · about ${formatDuration(seconds)} of speech` : ""}
          </span>
          {running ? (
            <button className="btn large" onClick={stop}>
              <Square size={18} /> Stop
            </button>
          ) : (
            <button className="btn primary large" onClick={() => generate()} disabled={!canGenerate} title="Ctrl+Enter">
              <Wand2 size={18} /> Generate
            </button>
          )}
        </div>
      </div>

      {missing && <NeedsModel modelKey={missing}>Download the voice model to start generating</NeedsModel>}
      {!missing && !modelReady && models[modelKey] && !running && (
        <NeedsModel modelKey={modelKey}>The voice model isn't downloaded yet</NeedsModel>
      )}

      {runner.state.error && !running && (
        <div className="callout bad">
          <span>{runner.state.error}</span>
          <button className="btn small" onClick={() => generate()}>
            <RotateCcw size={14} /> Try again
          </button>
        </div>
      )}

      {running && (
        <div className="result card live">
          <div className="row-between">
            <span className="status-line">
              <Loader2 className="spin" size={16} /> {runner.state.status || "Generating…"}
            </span>
            {segments.length > 1 && (
              <span className="small muted">
                Part {Math.min(doneCount + 1, segments.length)} of {segments.length}
              </span>
            )}
          </div>
          <Waveform peaks={runner.state.peaks.length ? runner.state.peaks : [0]} height={64} ariaLabel="Audio being generated" />
          <div className="row-between small muted">
            <span className="mono">{formatDuration(runner.state.generatedSeconds)} generated</span>
            <span>{runner.state.livePlaying ? "Playing as it's created" : ""}</span>
          </div>
          {segments.length > 1 && (
            <div className="seg-chips">
              {segments.map((s) => (
                <span key={s.index} className={`seg-chip ${s.status}`} title={s.text}>
                  <span className="seg-text">{s.text}</span>
                </span>
              ))}
            </div>
          )}
        </div>
      )}

      {!running && item && (
        <div className="result card">
          <Player ref={playerRef} src={audioSrc} peaks={item.peaks} duration={item.duration} marks={segmentMarks(item)} autoPlay={false}>
            <a ref={downloadRef} className="btn small primary" href={downloadHref} download title="Ctrl+S">
              <Download size={14} /> {fmt.toUpperCase()}
            </a>
            <a className="btn small ghost" href={fmt === "mp3" ? `/api/history/${item.id}/audio.wav?download=1` : `/api/history/${item.id}/audio.mp3`} download>
              {fmt === "mp3" ? "WAV" : "MP3"}
            </a>
            <button className="btn small ghost" onClick={() => generate({ newSeed: true })} title="Generate the whole thing again with a different take">
              <Dices size={14} /> New take
            </button>
          </Player>
          {item.segments && item.segments.length > 0 && (
            <div className="parts">
              <div className="small muted">{item.segments.length > 1 ? "Something off? Click a part to redo just that part." : "Something off? Click to redo it."}</div>
              <div className="seg-chips">
                {item.segments.map((s) => (
                  <button key={s.index} className={`seg-chip done ${s.takes.length > 1 ? "multi" : ""}`} onClick={() => setEditing(s.index)} title={s.takes[s.active]?.text ?? s.text}>
                    <span className="seg-text">{s.takes[s.active]?.text ?? s.text}</span>
                    {s.takes.length > 1 && <span className="take-count">{s.active + 1}/{s.takes.length}</span>}
                  </button>
                ))}
              </div>
            </div>
          )}
          <div className="small muted result-meta">
            {item.voice_name}
            {item.speed ? ` · made ${item.speed.toFixed(1)}× faster than real time` : ""}
          </div>
        </div>
      )}

      {!running && !item && !runner.state.error && !missing && (
        <div className="result placeholder">
          <p className="muted">
            Your audio will appear here. Press <kbd>Ctrl</kbd> + <kbd>Enter</kbd> to generate, <kbd>Esc</kbd> to stop.
          </p>
        </div>
      )}

      {editing !== null && item?.segments && (
        <SegmentEditor
          item={item}
          segment={item.segments.find((s) => s.index === editing)!}
          onClose={() => setEditing(null)}
          onUpdated={(it) => {
            setItem(it);
            bumpHistory();
          }}
        />
      )}
    </div>
  );
}

function VoicePicker({ voices, value, onChange }: { voices: Voice[]; value: string | null; onChange: (id: string) => void }) {
  const { go } = useApp();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const current = voices.find((v) => v.id === value);

  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => {
      if (!ref.current?.contains(e.target as Node)) setOpen(false);
    };
    window.addEventListener("mousedown", close);
    return () => window.removeEventListener("mousedown", close);
  }, [open]);

  return (
    <div className="voice-picker" ref={ref}>
      <button className="voice-picker-btn" onClick={() => setOpen((o) => !o)} aria-haspopup="listbox" aria-expanded={open}>
        {current ? <VoiceAvatar voice={current} size={32} /> : <div className="avatar placeholder" style={{ width: 32, height: 32 }} />}
        <div className="voice-picker-label">
          <span className="small muted">Voice</span>
          <strong>{current?.name ?? "Choose a voice"}</strong>
        </div>
        <ChevronDown size={16} />
      </button>
      {open && (
        <div className="voice-picker-menu" role="listbox">
          {voices.map((v) => (
            <button
              key={v.id}
              role="option"
              aria-selected={v.id === value}
              className={v.id === value ? "selected" : ""}
              onClick={() => {
                onChange(v.id);
                setOpen(false);
              }}
            >
              <VoiceAvatar voice={v} size={28} />
              <span className="grow">{v.name}</span>
              <span className="small muted">{v.language === "Auto" ? "" : v.language}</span>
            </button>
          ))}
          <button className="new-voice" onClick={() => go("voices")}>
            <Plus size={16} /> New voice
          </button>
        </div>
      )}
    </div>
  );
}

function AdvancedPanel({
  seed,
  setSeed,
  instruct,
  setInstruct,
  lastSeed,
  onClose,
}: {
  seed: number | null;
  setSeed: (s: number | null) => void;
  instruct: string;
  setInstruct: (s: string) => void;
  lastSeed: number | null;
  onClose: () => void;
}) {
  const { settings, models, engine, updateSettings } = useApp();
  const [temp, setTemp] = useState(settings!.temperature);
  const [sentence, setSentence] = useState(settings!.sentence_pause_ms);
  const [paragraph, setParagraph] = useState(settings!.paragraph_pause_ms);
  const s = settings!;
  const baseModels = Object.values(models).filter((m) => m.kind === "base");
  const supportsHint = engine?.engine?.backend !== "ggml";

  const commit = (patch: Partial<Settings>) => void updateSettings(patch);

  return (
    <div className="advanced card">
      <div className="row-between">
        <h3>Fine-tune</h3>
        <button className="icon-btn" onClick={onClose} aria-label="Close fine-tune">
          <X size={16} />
        </button>
      </div>
      <div className="advanced-grid">
        <label className="field">
          <span>Quality</span>
          <select value={s.model_key} onChange={(e) => commit({ model_key: e.target.value })}>
            {baseModels.map((m) => (
              <option key={m.key} value={m.key}>
                {m.label}
                {m.installed ? "" : " (not downloaded)"}
              </option>
            ))}
          </select>
        </label>

        <label className="field">
          <span>
            Variation <span className="muted">· {temp < 0.75 ? "steady" : temp > 1.0 ? "lively" : "natural"}</span>
          </span>
          <input
            type="range"
            min={0.5}
            max={1.2}
            step={0.05}
            value={temp}
            onChange={(e) => setTemp(Number(e.target.value))}
            onPointerUp={() => commit({ temperature: temp })}
            onKeyUp={() => commit({ temperature: temp })}
          />
          <span className="range-labels small muted">
            <span>Steady</span>
            <span>Lively</span>
          </span>
        </label>

        <label className="field">
          <span>Voice match</span>
          <select value={s.clone_mode} onChange={(e) => commit({ clone_mode: e.target.value as Settings["clone_mode"] })}>
            <option value="icl">Closest match (recommended)</option>
            <option value="xvec">Looser match (ignores the sample's words)</option>
          </select>
        </label>

        <label className="field">
          <span>Pause between sentences · {sentence / 1000} s</span>
          <input
            type="range"
            min={0}
            max={1500}
            step={50}
            value={sentence}
            onChange={(e) => setSentence(Number(e.target.value))}
            onPointerUp={() => commit({ sentence_pause_ms: sentence })}
            onKeyUp={() => commit({ sentence_pause_ms: sentence })}
          />
        </label>

        <label className="field">
          <span>Pause between paragraphs · {paragraph / 1000} s</span>
          <input
            type="range"
            min={0}
            max={3000}
            step={100}
            value={paragraph}
            onChange={(e) => setParagraph(Number(e.target.value))}
            onPointerUp={() => commit({ paragraph_pause_ms: paragraph })}
            onKeyUp={() => commit({ paragraph_pause_ms: paragraph })}
          />
        </label>

        <label className="field">
          <span>Take number (seed)</span>
          <div className="row gap">
            <input
              type="number"
              placeholder="Random each time"
              value={seed ?? ""}
              min={0}
              onChange={(e) => setSeed(e.target.value === "" ? null : Math.max(0, Math.floor(Number(e.target.value))))}
            />
            {lastSeed !== null && seed !== lastSeed && (
              <button className="btn ghost small" onClick={() => setSeed(lastSeed)} title="Reuse the last take's number to reproduce it">
                Reuse last
              </button>
            )}
            {seed !== null && (
              <button className="btn ghost small" onClick={() => setSeed(null)}>
                Random
              </button>
            )}
          </div>
        </label>

        {supportsHint && (
          <label className="field span-2">
            <span>Delivery hint (optional, experimental)</span>
            <input value={instruct} onChange={(e) => setInstruct(e.target.value)} placeholder="e.g. speak slowly and calmly" maxLength={300} />
          </label>
        )}

        <label className="check">
          <input type="checkbox" checked={s.normalize} onChange={(e) => commit({ normalize: e.target.checked })} /> Even out the volume
        </label>
      </div>
    </div>
  );
}

function SegmentEditor({ item, segment, onClose, onUpdated }: { item: HistoryItem; segment: Segment; onClose: () => void; onUpdated: (it: HistoryItem) => void }) {
  const { toastError } = useApp();
  const runner = useJobRunner();
  const [text, setText] = useState(segment.takes[segment.active]?.text ?? segment.text);
  const [busy, setBusy] = useState<number | null>(null);

  useEffect(() => {
    if (runner.state.item) onUpdated(runner.state.item);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [runner.state.item]);

  const redo = () => {
    void runner
      .run(() => api.post<{ id: string }>(`/history/${item.id}/segments/${segment.index}/regenerate`, { text: text.trim() !== segment.text ? text : null }))
      .catch(toastError);
  };

  const choose = async (take: number) => {
    setBusy(take);
    try {
      onUpdated(await api.put<HistoryItem>(`/history/${item.id}/segments/${segment.index}/active`, { take }));
    } catch (err) {
      toastError(err);
    } finally {
      setBusy(null);
    }
  };

  return (
    <Modal title={`Redo part ${segment.index + 1}`} onClose={onClose} wide>
      <label className="field">
        <span>Text for this part (you can fix wording or spelling here)</span>
        <textarea rows={3} value={text} onChange={(e) => setText(e.target.value)} maxLength={1000} />
      </label>
      <div className="row gap center">
        {runner.state.running ? (
          <>
            <button className="btn" onClick={() => void runner.cancel()}>
              <Square size={16} /> Stop
            </button>
            <span className="small muted">
              <Loader2 className="spin" size={14} /> {runner.state.status || "Generating…"}
            </span>
          </>
        ) : (
          <button className="btn primary" onClick={redo} disabled={!text.trim()}>
            <RotateCcw size={16} /> Redo this part
          </button>
        )}
      </div>
      {runner.state.error && <div className="callout bad">{runner.state.error}</div>}
      <h3>Takes</h3>
      <div className="take-list">
        {segment.takes.map((t, i) => (
          <div key={t.file} className={`take-row ${i === segment.active ? "active" : ""}`}>
            <span className="take-num">#{i + 1}</span>
            <div className="grow">
              <TakePlayer url={`/api/history/${item.id}/segments/${segment.index}/takes/${i}/audio?f=${encodeURIComponent(t.file)}`} duration={t.duration} />
              {t.text !== segment.text && <div className="small muted">“{t.text}”</div>}
            </div>
            {i === segment.active ? (
              <span className="badge ok">In use</span>
            ) : (
              <button className="btn small" onClick={() => void choose(i)} disabled={busy !== null}>
                {busy === i ? <Loader2 className="spin" size={14} /> : null} Use this
              </button>
            )}
          </div>
        ))}
      </div>
      <p className="small muted">The full clip is rebuilt automatically with the take you choose.</p>
    </Modal>
  );
}

function TakePlayer({ url, duration }: { url: string; duration: number }) {
  const peaks = usePeaks(url);
  return <Player src={url} peaks={peaks} duration={duration} compact />;
}