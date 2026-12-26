import { useEffect, useRef, useState } from "react";
import { Check, Mic, MoreHorizontal, Pencil, Play, Plus, Sparkles, Square, Star, Trash2, Upload, Wand2 } from "lucide-react";
import { api, timeAgo, type Voice } from "../api";
import { Confirm, Modal } from "../components/Modal";
import { Player } from "../components/Player";
import { VoiceCreator } from "../components/VoiceCreator";
import { audioContext } from "../lib/audio";
import { useJobRunner } from "../lib/useJob";
import { useApp } from "../store";

const AVATAR_COLORS = ["#7c5cff", "#ff6b8b", "#1fb59a", "#f5a524", "#3b82f6", "#c05cff", "#ef6c3a", "#14a3c7"];

export function avatarColor(id: string): string {
  let h = 0;
  for (let i = 0; i < id.length; i++) h = (h * 31 + id.charCodeAt(i)) >>> 0;
  return AVATAR_COLORS[h % AVATAR_COLORS.length];
}

export function VoiceAvatar({ voice, size = 44 }: { voice: Pick<Voice, "id" | "name" | "source">; size?: number }) {
  const initials = voice.name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((w) => w[0]!.toUpperCase())
    .join("");
  return (
    <div className="avatar" style={{ width: size, height: size, background: avatarColor(voice.id), fontSize: size * 0.38 }}>
      {voice.source === "design" ? <Sparkles size={size * 0.45} /> : initials || "?"}
    </div>
  );
}

const peakCache = new Map<string, number[]>();

/** Lazily computes waveform peaks for a reference sample (cached per URL). */
export function usePeaks(url: string | null): number[] {
  const [peaks, setPeaks] = useState<number[]>(() => (url && peakCache.get(url)) || []);
  useEffect(() => {
    if (!url) return;
    const cached = peakCache.get(url);
    if (cached) {
      setPeaks(cached);
      return;
    }
    let cancelled = false;
    fetch(url)
      .then((r) => r.arrayBuffer())
      .then((buf) => audioContext().decodeAudioData(buf))
      .then((ab) => {
        const ch = ab.getChannelData(0);
        const n = 160;
        const size = Math.max(1, Math.floor(ch.length / n));
        const out: number[] = [];
        for (let i = 0; i < ch.length; i += size) {
          let m = 0;
          for (let j = i; j < Math.min(ch.length, i + size); j++) m = Math.max(m, Math.abs(ch[j]));
          out.push(m);
        }
        peakCache.set(url, out);
        if (!cancelled) setPeaks(out);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [url]);
  return peaks;
}

export function styleUrl(voice: Voice, styleId?: string): string {
  return `/api/voices/${voice.id}/styles/${styleId ?? voice.default_style_id}/audio`;
}

export function VoicesPage() {
  const { voices, voicesLoaded, settings, refreshVoices, updateSettings, openInStudio, toast, toastError } = useApp();
  const [creating, setCreating] = useState(false);
  const [detail, setDetail] = useState<Voice | null>(null);
  const [deleting, setDeleting] = useState<Voice | null>(null);
  const [menu, setMenu] = useState<string | null>(null);

  useEffect(() => {
    void refreshVoices();
  }, [refreshVoices]);

  useEffect(() => {
    if (!menu) return;
    const close = () => setMenu(null);
    window.addEventListener("click", close);
    return () => window.removeEventListener("click", close);
  }, [menu]);

  const remove = async (v: Voice) => {
    try {
      await api.del(`/voices/${v.id}`);
      await refreshVoices();
      toast(`Deleted “${v.name}”`);
    } catch (err) {
      toastError(err);
    }
  };

  const setDefault = async (v: Voice) => {
    await updateSettings({ default_voice_id: v.id });
    toast(`“${v.name}” is now your default voice`);
  };

  const live = detail ? voices.find((v) => v.id === detail.id) ?? detail : null;

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <h1>Voices</h1>
          <p className="muted">Each voice is made from a short sample. Add more samples to one voice for different moods.</p>
        </div>
        {voices.length > 0 && (
          <button className="btn primary" onClick={() => setCreating(true)}>
            <Plus size={18} /> New voice
          </button>
        )}
      </header>

      {voicesLoaded && voices.length === 0 && (
        <div className="empty-hero">
          <div className="empty-icon">
            <Mic size={36} />
          </div>
          <h2>Create your first voice</h2>
          <p className="muted">Record yourself for about 15 seconds, or upload a clip of the voice you want. It takes about a minute.</p>
          <div className="row gap center">
            <button className="btn primary large" onClick={() => setCreating(true)}>
              <Mic size={18} /> Record a voice
            </button>
            <button className="btn large" onClick={() => setCreating(true)}>
              <Upload size={18} /> Upload audio
            </button>
          </div>
        </div>
      )}

      <div className="voice-grid">
        {voices.map((v) => (
          <VoiceCard
            key={v.id}
            voice={v}
            isDefault={settings?.default_voice_id === v.id}
            menuOpen={menu === v.id}
            onMenu={(e) => {
              e.stopPropagation();
              setMenu(menu === v.id ? null : v.id);
            }}
            onOpen={() => setDetail(v)}
            onUse={() => openInStudio({ voiceId: v.id })}
            onDefault={() => void setDefault(v)}
            onDelete={() => setDeleting(v)}
          />
        ))}
      </div>

      {creating && (
        <Modal title="New voice" onClose={() => setCreating(false)} wide>
          <VoiceCreator
            onCreated={(v) => {
              setCreating(false);
              toast(`Voice “${v.name}” is ready`);
              setDetail(v);
            }}
          />
        </Modal>
      )}

      {live && <VoiceDetail voice={live} onClose={() => setDetail(null)} onDelete={() => setDeleting(live)} />}

      {deleting && (
        <Confirm
          title={`Delete “${deleting.name}”?`}
          message="The voice and its samples will be removed. Clips you already made with it stay in History."
          confirmLabel="Delete voice"
          onConfirm={() => {
            void remove(deleting);
            if (detail?.id === deleting.id) setDetail(null);
            setDeleting(null);
          }}
          onClose={() => setDeleting(null)}
        />
      )}
    </div>
  );
}

function VoiceCard({
  voice,
  isDefault,
  menuOpen,
  onMenu,
  onOpen,
  onUse,
  onDefault,
  onDelete,
}: {
  voice: Voice;
  isDefault: boolean;
  menuOpen: boolean;
  onMenu: (e: React.MouseEvent) => void;
  onOpen: () => void;
  onUse: () => void;
  onDefault: () => void;
  onDelete: () => void;
}) {
  const url = styleUrl(voice);
  const peaks = usePeaks(url);
  const main = voice.styles.find((s) => s.id === voice.default_style_id) ?? voice.styles[0];
  return (
    <div className="voice-card card">
      <div className="voice-card-head">
        <button className="voice-card-title" onClick={onOpen}>
          <VoiceAvatar voice={voice} />
          <div>
            <strong>
              {voice.name} {isDefault && <Star size={14} className="star" fill="currentColor" aria-label="Default voice" />}
            </strong>
            <div className="small muted">
              {voice.language === "Auto" ? "Any language" : voice.language} · {voice.styles.length} sample{voice.styles.length === 1 ? "" : "s"}
            </div>
          </div>
        </button>
        <div className="menu-wrap">
          <button className="icon-btn" onClick={onMenu} aria-label="More actions">
            <MoreHorizontal size={18} />
          </button>
          {menuOpen && (
            <div className="menu" role="menu">
              <button onClick={onOpen}>
                <Pencil size={14} /> Edit & samples
              </button>
              {!isDefault && (
                <button onClick={onDefault}>
                  <Star size={14} /> Make default
                </button>
              )}
              <button className="danger" onClick={onDelete}>
                <Trash2 size={14} /> Delete
              </button>
            </div>
          )}
        </div>
      </div>
      {main && <Player src={url} peaks={peaks} duration={main.duration} compact />}
      <div className="row-between">
        <span className="small muted">{timeAgo(voice.created_at)}</span>
        <button className="btn small primary" onClick={onUse}>
          <Wand2 size={14} /> Use in Studio
        </button>
      </div>
    </div>
  );
}

function VoiceDetail({ voice, onClose, onDelete }: { voice: Voice; onClose: () => void; onDelete: () => void }) {
  const { system, refreshVoices, toast, toastError, openInStudio } = useApp();
  const [name, setName] = useState(voice.name);
  const [adding, setAdding] = useState(false);
  const [editing, setEditing] = useState<string | null>(null);
  const [draft, setDraft] = useState({ label: "", ref_text: "" });
  const [deletingStyle, setDeletingStyle] = useState<string | null>(null);
  const nameTimer = useRef<number>(0);

  useEffect(() => setName(voice.name), [voice.id, voice.name]);

  const patch = async (body: Record<string, unknown>) => {
    try {
      await api.patch(`/voices/${voice.id}`, body);
      await refreshVoices();
    } catch (err) {
      toastError(err);
    }
  };

  const saveStyle = async (sid: string) => {
    try {
      await api.patch(`/voices/${voice.id}/styles/${sid}`, draft);
      await refreshVoices();
      setEditing(null);
    } catch (err) {
      toastError(err);
    }
  };

  const removeStyle = async (sid: string) => {
    try {
      await api.del(`/voices/${voice.id}/styles/${sid}`);
      await refreshVoices();
    } catch (err) {
      toastError(err);
    }
  };

  if (adding) {
    return (
      <Modal title={`Add a sample to “${voice.name}”`} onClose={() => setAdding(false)} wide>
        <p className="muted small">
          Extra samples let one voice speak in different moods — e.g. “Calm”, “Excited” or “Whisper”. Pick which one to use in the Studio.
        </p>
        <VoiceCreator
          addStyleTo={voice}
          allowDesign={false}
          onCreated={() => {
            setAdding(false);
            toast("Sample added");
          }}
        />
      </Modal>
    );
  }

  return (
    <Modal
      title="Voice details"
      onClose={onClose}
      wide
      footer={
        <>
          <button className="btn ghost danger" onClick={onDelete}>
            <Trash2 size={16} /> Delete voice
          </button>
          <div className="grow" />
          <button
            className="btn primary"
            onClick={() => {
              onClose();
              openInStudio({ voiceId: voice.id });
            }}
          >
            <Wand2 size={16} /> Use in Studio
          </button>
        </>
      }
    >
      <div className="row gap center">
        <VoiceAvatar voice={voice} size={56} />
        <label className="field grow">
          <span>Name</span>
          <input
            value={name}
            maxLength={60}
            onChange={(e) => {
              const v = e.target.value;
              setName(v);
              window.clearTimeout(nameTimer.current);
              if (v.trim()) nameTimer.current = window.setTimeout(() => void patch({ name: v.trim() }), 600);
            }}
          />
        </label>
        <label className="field">
          <span>Language</span>
          <select value={voice.language} onChange={(e) => void patch({ language: e.target.value })}>
            {(system?.languages ?? ["Auto"]).map((l) => (
              <option key={l} value={l}>
                {l === "Auto" ? "Auto-detect" : l}
              </option>
            ))}
          </select>
        </label>
      </div>
      {voice.design_prompt && (
        <p className="small muted">
          <Sparkles size={12} /> Designed from: “{voice.design_prompt}”
        </p>
      )}

      <div className="row-between section-head">
        <h3>Samples</h3>
        <button className="btn small" onClick={() => setAdding(true)}>
          <Plus size={14} /> Add sample
        </button>
      </div>
      <div className="style-list">
        {voice.styles.map((s) => (
          <StyleRow
            key={s.id}
            voice={voice}
            styleId={s.id}
            isMain={s.id === voice.default_style_id}
            editing={editing === s.id}
            draft={draft}
            setDraft={setDraft}
            onEdit={() => {
              setDraft({ label: s.label, ref_text: s.ref_text });
              setEditing(s.id);
            }}
            onCancel={() => setEditing(null)}
            onSave={() => void saveStyle(s.id)}
            onMain={() => void patch({ default_style_id: s.id })}
            onDelete={voice.styles.length > 1 ? () => setDeletingStyle(s.id) : undefined}
          />
        ))}
      </div>

      <QuickTest voice={voice} />

      {deletingStyle && (
        <Confirm
          title="Delete this sample?"
          message="The voice keeps its other samples."
          confirmLabel="Delete sample"
          onConfirm={() => {
            void removeStyle(deletingStyle);
            setDeletingStyle(null);
          }}
          onClose={() => setDeletingStyle(null)}
        />
      )}
    </Modal>
  );
}

function StyleRow({
  voice,
  styleId,
  isMain,
  editing,
  draft,
  setDraft,
  onEdit,
  onCancel,
  onSave,
  onMain,
  onDelete,
}: {
  voice: Voice;
  styleId: string;
  isMain: boolean;
  editing: boolean;
  draft: { label: string; ref_text: string };
  setDraft: (d: { label: string; ref_text: string }) => void;
  onEdit: () => void;
  onCancel: () => void;
  onSave: () => void;
  onMain: () => void;
  onDelete?: () => void;
}) {
  const style = voice.styles.find((s) => s.id === styleId)!;
  const url = styleUrl(voice, styleId);
  const peaks = usePeaks(url);
  return (
    <div className={`style-row ${isMain ? "main" : ""}`}>
      <div className="row-between">
        <div className="row gap center">
          <strong>{style.label}</strong>
          {isMain && <span className="badge ok">Main</span>}
        </div>
        <div className="row gap">
          {!isMain && (
            <button className="btn ghost small" onClick={onMain} title="Use this sample by default">
              <Star size={14} /> Make main
            </button>
          )}
          {!editing && (
            <button className="btn ghost small" onClick={onEdit}>
              <Pencil size={14} /> Edit
            </button>
          )}
          {onDelete && (
            <button className="icon-btn" onClick={onDelete} aria-label="Delete sample">
              <Trash2 size={16} />
            </button>
          )}
        </div>
      </div>
      <Player src={url} peaks={peaks} duration={style.duration} compact />
      {editing ? (
        <div className="style-edit">
          <label className="field">
            <span>Sample name</span>
            <input value={draft.label} onChange={(e) => setDraft({ ...draft, label: e.target.value })} maxLength={40} />
          </label>
          <label className="field">
            <span>Words spoken in the sample</span>
            <textarea rows={3} value={draft.ref_text} onChange={(e) => setDraft({ ...draft, ref_text: e.target.value })} />
          </label>
          <div className="row gap row-end">
            <button className="btn ghost small" onClick={onCancel}>
              Cancel
            </button>
            <button className="btn small primary" onClick={onSave} disabled={!draft.ref_text.trim()}>
              <Check size={14} /> Save
            </button>
          </div>
        </div>
      ) : (
        <p className="small muted transcript-preview">“{style.ref_text}”</p>
      )}
    </div>
  );
}

const TEST_LINES = [
  "Hi there! This is my new voice. How does it sound?",
  "The quick brown fox jumps over the lazy dog, and then takes a well-deserved nap.",
  "Thanks for calling. Your order has been shipped and should arrive on Thursday.",
];

function QuickTest({ voice }: { voice: Voice }) {
  const { toastError, bumpHistory } = useApp();
  const runner = useJobRunner();
  const [text, setText] = useState(TEST_LINES[0]);
  const { running, item, error } = runner.state;

  useEffect(() => {
    if (error) toastError(new Error(error));
  }, [error, toastError]);

  useEffect(() => {
    if (item) bumpHistory();
  }, [item, bumpHistory]);

  const speak = () => {
    void runner.run(() => api.post<{ id: string }>("/generate", { voice_id: voice.id, text })).catch(() => undefined);
  };

  return (
    <div className="quick-test card subtle">
      <h3>Test this voice</h3>
      <div className="row gap">
        <input className="grow" value={text} onChange={(e) => setText(e.target.value)} maxLength={300} onKeyDown={(e) => e.key === "Enter" && !running && text.trim() && speak()} />
        {running ? (
          <button className="btn" onClick={() => void runner.cancel()}>
            <Square size={16} /> Stop
          </button>
        ) : (
          <button className="btn primary" onClick={speak} disabled={!text.trim()}>
            <Play size={16} /> Speak
          </button>
        )}
      </div>
      <div className="chips">
        {TEST_LINES.map((l) => (
          <button key={l} className="chip-btn" onClick={() => setText(l)}>
            {l.slice(0, 30)}…
          </button>
        ))}
      </div>
      {running && <span className="small muted">{runner.state.status || "Speaking…"}</span>}
      {item && !running && <Player key={item.id} src={`/api/history/${item.id}/audio.wav`} peaks={item.peaks} duration={item.duration} compact />}
    </div>
  );
}