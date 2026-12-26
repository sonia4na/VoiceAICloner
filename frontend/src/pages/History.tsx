import { useCallback, useEffect, useState } from "react";
import { Download, History as HistoryIcon, Pencil, Search, Star, Trash2, Wand2 } from "lucide-react";
import { api, historyDate, type HistoryItem } from "../api";
import { Confirm } from "../components/Modal";
import { Player } from "../components/Player";
import { useApp } from "../store";
import { VoiceAvatar } from "./Voices";

const PAGE = 30;

export function HistoryPage() {
  const { voices, historyVersion, openInStudio, settings, toast, toastError } = useApp();
  const [items, setItems] = useState<HistoryItem[]>([]);
  const [total, setTotal] = useState(0);
  const [loaded, setLoaded] = useState(false);
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const [voiceId, setVoiceId] = useState("");
  const [favOnly, setFavOnly] = useState(false);
  const [renaming, setRenaming] = useState<string | null>(null);
  const [title, setTitle] = useState("");
  const [confirmClear, setConfirmClear] = useState(false);
  const [deleting, setDeleting] = useState<HistoryItem | null>(null);

  useEffect(() => {
    const t = window.setTimeout(() => setQuery(q.trim()), 250);
    return () => window.clearTimeout(t);
  }, [q]);

  const load = useCallback(
    async (offset = 0) => {
      const params = new URLSearchParams({ limit: String(offset ? PAGE : Math.max(PAGE, items.length)), offset: String(offset) });
      if (query) params.set("q", query);
      if (voiceId) params.set("voice_id", voiceId);
      try {
        const res = await api.get<{ total: number; items: HistoryItem[] }>(`/history?${params}`);
        setTotal(res.total);
        setItems((prev) => (offset ? [...prev, ...res.items] : res.items));
      } catch (err) {
        toastError(err);
      } finally {
        setLoaded(true);
      }
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [query, voiceId, toastError],
  );

  useEffect(() => {
    void load(0);
  }, [load, historyVersion]);

  const patch = async (item: HistoryItem, body: { title?: string | null; favorite?: boolean }) => {
    try {
      const updated = await api.patch<HistoryItem>(`/history/${item.id}`, body);
      setItems((list) => list.map((i) => (i.id === item.id ? { ...i, title: updated.title, favorite: updated.favorite } : i)));
    } catch (err) {
      toastError(err);
    }
  };

  const remove = async (item: HistoryItem) => {
    try {
      await api.del(`/history/${item.id}`);
      setItems((list) => list.filter((i) => i.id !== item.id));
      setTotal((t) => t - 1);
    } catch (err) {
      toastError(err);
    }
  };

  const clearAll = async () => {
    try {
      const res = await api.del<{ deleted: number }>("/history");
      setItems([]);
      setTotal(0);
      toast(`Deleted ${res.deleted} clip${res.deleted === 1 ? "" : "s"}`);
    } catch (err) {
      toastError(err);
    }
  };

  const shown = favOnly ? items.filter((i) => i.favorite) : items;
  const fmt = settings?.output_format ?? "wav";

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <h1>History</h1>
          <p className="muted">Everything you've generated is saved here on your computer.</p>
        </div>
        {total > 0 && (
          <button className="btn ghost danger" onClick={() => setConfirmClear(true)}>
            <Trash2 size={16} /> Clear all
          </button>
        )}
      </header>

      <div className="toolbar">
        <div className="search">
          <Search size={16} />
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search your clips…" aria-label="Search" />
        </div>
        <select value={voiceId} onChange={(e) => setVoiceId(e.target.value)} aria-label="Filter by voice">
          <option value="">All voices</option>
          {voices.map((v) => (
            <option key={v.id} value={v.id}>
              {v.name}
            </option>
          ))}
        </select>
        <button className={`btn ghost ${favOnly ? "active" : ""}`} onClick={() => setFavOnly((f) => !f)} aria-pressed={favOnly}>
          <Star size={16} fill={favOnly ? "currentColor" : "none"} /> Favourites
        </button>
      </div>

      {loaded && shown.length === 0 && (
        <div className="empty-hero small">
          <div className="empty-icon">
            <HistoryIcon size={32} />
          </div>
          <h2>{query || voiceId || favOnly ? "Nothing matches" : "No clips yet"}</h2>
          <p className="muted">{query || voiceId || favOnly ? "Try a different search or filter." : "Generate something in the Studio and it will show up here."}</p>
        </div>
      )}

      <div className="history-list">
        {shown.map((item) => {
          const voice = voices.find((v) => v.id === item.voice_id);
          return (
            <div key={item.id} className="history-row card">
              <div className="history-head">
                <VoiceAvatar voice={voice ?? { id: item.voice_id, name: item.voice_name || "?", source: "recording" }} size={36} />
                <div className="grow history-title">
                  {renaming === item.id ? (
                    <input
                      autoFocus
                      value={title}
                      maxLength={80}
                      onChange={(e) => setTitle(e.target.value)}
                      onBlur={() => {
                        setRenaming(null);
                        if (title.trim() !== (item.title ?? "")) void patch(item, { title: title.trim() || null });
                      }}
                      onKeyDown={(e) => {
                        if (e.key === "Enter") (e.target as HTMLInputElement).blur();
                        if (e.key === "Escape") setRenaming(null);
                      }}
                    />
                  ) : (
                    <button
                      className="title-btn"
                      onClick={() => {
                        setTitle(item.title ?? "");
                        setRenaming(item.id);
                      }}
                      title="Rename"
                    >
                      <strong>{item.title || item.text.replace(/\[[^\]]*\]/g, "").replace(/\s+/g, " ").trim()}</strong>
                      <Pencil size={12} className="hover-icon" />
                    </button>
                  )}
                  <div className="small muted">
                    {item.voice_name} · {historyDate(item.id, item.created_at)}
                  </div>
                </div>
                <button className={`icon-btn ${item.favorite ? "star" : ""}`} onClick={() => void patch(item, { favorite: !item.favorite })} aria-label={item.favorite ? "Remove from favourites" : "Add to favourites"}>
                  <Star size={18} fill={item.favorite ? "currentColor" : "none"} />
                </button>
              </div>
              {item.title && <p className="small muted history-text">{item.text}</p>}
              <Player src={`/api/history/${item.id}/audio.wav`} peaks={item.peaks ?? []} duration={item.duration} compact>
                <div className="row gap history-actions">
                  <a className="icon-btn" href={fmt === "mp3" ? `/api/history/${item.id}/audio.mp3` : `/api/history/${item.id}/audio.wav?download=1`} download title={`Download ${fmt.toUpperCase()}`}>
                    <Download size={16} />
                  </a>
                  <button className="icon-btn" onClick={() => openInStudio({ item })} title="Open in Studio">
                    <Wand2 size={16} />
                  </button>
                  <button className="icon-btn" onClick={() => setDeleting(item)} title="Delete">
                    <Trash2 size={16} />
                  </button>
                </div>
              </Player>
            </div>
          );
        })}
      </div>

      {items.length < total && !favOnly && (
        <div className="row center">
          <button className="btn" onClick={() => void load(items.length)}>
            Load more ({total - items.length} left)
          </button>
        </div>
      )}

      {confirmClear && (
        <Confirm
          title="Delete all clips?"
          message={`This permanently deletes all ${total} clips from your computer. Your voices are kept.`}
          confirmLabel="Delete everything"
          onConfirm={() => void clearAll()}
          onClose={() => setConfirmClear(false)}
        />
      )}
      {deleting && (
        <Confirm
          title="Delete this clip?"
          message="It will be permanently removed from your computer."
          onConfirm={() => void remove(deleting)}
          onClose={() => setDeleting(null)}
        />
      )}
    </div>
  );
}
