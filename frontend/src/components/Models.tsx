import { Check, Download, Loader2, Trash2, X } from "lucide-react";
import { formatEta, formatSize, type ModelStatus } from "../api";
import { useApp } from "../store";

export function ProgressBar({ value, indeterminate }: { value: number; indeterminate?: boolean }) {
  return (
    <div className={`progress ${indeterminate ? "indeterminate" : ""}`} role="progressbar" aria-valuenow={Math.round(value * 100)} aria-valuemin={0} aria-valuemax={100}>
      <div className="progress-fill" style={{ width: `${Math.round(value * 100)}%` }} />
    </div>
  );
}

export function DownloadProgress({ model }: { model: ModelStatus }) {
  return (
    <div className="download-progress">
      <ProgressBar value={model.progress} />
      <div className="small muted row-between">
        <span>
          {formatSize(model.downloaded_mb)} of {formatSize(model.total_mb || model.size_mb)}
        </span>
        <span>
          {model.speed_mbps > 0 ? `${model.speed_mbps.toFixed(0)} MB/s · ` : ""}
          {formatEta(model.eta_s)}
        </span>
      </div>
    </div>
  );
}

export function ModelRow({ model, allowDelete = true }: { model: ModelStatus; allowDelete?: boolean }) {
  const { downloadModel, cancelDownload, deleteModel } = useApp();
  return (
    <div className="model-row">
      <div className="model-info">
        <div className="model-title">
          <strong>{model.label}</strong>
          <span className="badge">{formatSize(model.size_mb)}</span>
          {model.installed && (
            <span className="badge ok">
              <Check size={12} /> Installed
            </span>
          )}
        </div>
        <div className="small muted">{model.description}</div>
        {model.downloading && <DownloadProgress model={model} />}
        {model.error && !model.downloading && <div className="small error-text">{model.error}</div>}
      </div>
      <div className="model-actions">
        {model.downloading ? (
          <button className="btn ghost small" onClick={() => cancelDownload(model.key)}>
            <X size={14} /> Cancel
          </button>
        ) : model.installed ? (
          allowDelete && (
            <button className="btn ghost small" onClick={() => deleteModel(model.key)} title="Remove from disk">
              <Trash2 size={14} /> Remove
            </button>
          )
        ) : (
          <button className="btn small" onClick={() => downloadModel(model.key)}>
            <Download size={14} /> Download
          </button>
        )}
      </div>
    </div>
  );
}

/** Inline prompt shown where a feature needs a model that isn't downloaded yet. */
export function NeedsModel({ modelKey, children }: { modelKey: string; children?: React.ReactNode }) {
  const { models, downloadModel } = useApp();
  const m = models[modelKey];
  if (!m) return null;
  return (
    <div className="needs-model">
      <div>
        <strong>{children ?? `This needs the ${m.label} model`}</strong>
        <div className="small muted">
          One-time download, {formatSize(m.size_mb)}. {m.description}
        </div>
        {m.downloading && <DownloadProgress model={m} />}
        {m.error && !m.downloading && <div className="small error-text">{m.error}</div>}
      </div>
      {!m.downloading && (
        <button className="btn" onClick={() => downloadModel(modelKey)}>
          <Download size={16} /> Download
        </button>
      )}
      {m.downloading && <Loader2 className="spin" size={20} />}
    </div>
  );
}
