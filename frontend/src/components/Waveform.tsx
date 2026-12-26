import { useEffect, useRef, useState } from "react";

interface Props {
  peaks: number[];
  progress?: number;
  height?: number;
  onSeek?: (fraction: number) => void;
  selection?: [number, number];
  onSelection?: (sel: [number, number]) => void;
  marks?: number[];
  dim?: boolean;
  ariaLabel?: string;
}

function cssVar(el: HTMLElement, name: string): string {
  return getComputedStyle(el).getPropertyValue(name).trim();
}

function resamplePeaks(peaks: number[], bars: number): number[] {
  if (peaks.length === 0) return [];
  if (peaks.length <= bars) return peaks;
  const out: number[] = [];
  const step = peaks.length / bars;
  for (let i = 0; i < bars; i++) {
    let m = 0;
    for (let j = Math.floor(i * step); j < Math.floor((i + 1) * step); j++) m = Math.max(m, peaks[j] ?? 0);
    out.push(m);
  }
  return out;
}

export function Waveform({ peaks, progress = 0, height = 64, onSeek, selection, onSelection, marks, dim, ariaLabel }: Props) {
  const wrapRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [width, setWidth] = useState(600);
  const drag = useRef<null | "start" | "end">(null);

  useEffect(() => {
    const el = wrapRef.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setWidth(el.clientWidth));
    ro.observe(el);
    setWidth(el.clientWidth);
    return () => ro.disconnect();
  }, []);

  useEffect(() => {
    const canvas = canvasRef.current;
    const wrap = wrapRef.current;
    if (!canvas || !wrap) return;
    const dpr = window.devicePixelRatio || 1;
    canvas.width = Math.max(1, Math.floor(width * dpr));
    canvas.height = Math.floor(height * dpr);
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, width, height);
    const played = cssVar(wrap, "--accent") || "#7c5cff";
    const rest = cssVar(wrap, "--wave") || "#c9c3e6";
    const barW = 2;
    const gap = 1.5;
    const bars = Math.max(1, Math.floor(width / (barW + gap)));
    const data = resamplePeaks(peaks, bars);
    const top = data.reduce((m, v) => Math.max(m, v), 1e-6);
    const mid = height / 2;
    const sel = selection;
    for (let i = 0; i < data.length; i++) {
      const x = i * (barW + gap);
      const frac = data.length > 1 ? i / (data.length - 1) : 0;
      const h = Math.max(2, Math.pow(data[i] / top, 0.8) * (height - 6));
      const inSel = !sel || (frac >= sel[0] && frac <= sel[1]);
      ctx.globalAlpha = dim ? 0.45 : inSel ? 1 : 0.3;
      ctx.fillStyle = frac <= progress && progress > 0 ? played : rest;
      ctx.beginPath();
      ctx.roundRect(x, mid - h / 2, barW, h, 1);
      ctx.fill();
    }
    ctx.globalAlpha = 1;
    if (marks) {
      ctx.fillStyle = cssVar(wrap, "--muted") || "#999";
      for (const m of marks) ctx.fillRect(Math.round(m * width), 2, 1, height - 4);
    }
  }, [peaks, progress, width, height, selection, marks, dim]);

  const fractionAt = (clientX: number) => {
    const rect = wrapRef.current!.getBoundingClientRect();
    return Math.min(1, Math.max(0, (clientX - rect.left) / rect.width));
  };

  const onPointerDown = (e: React.PointerEvent) => {
    const f = fractionAt(e.clientX);
    if (selection && onSelection) {
      const which = Math.abs(f - selection[0]) < Math.abs(f - selection[1]) ? "start" : "end";
      drag.current = which;
      (e.target as HTMLElement).setPointerCapture(e.pointerId);
      onSelection(which === "start" ? [Math.min(f, selection[1] - 0.01), selection[1]] : [selection[0], Math.max(f, selection[0] + 0.01)]);
      return;
    }
    onSeek?.(f);
  };

  const onPointerMove = (e: React.PointerEvent) => {
    if (!drag.current || !selection || !onSelection) return;
    const f = fractionAt(e.clientX);
    onSelection(drag.current === "start" ? [Math.min(f, selection[1] - 0.01), selection[1]] : [selection[0], Math.max(f, selection[0] + 0.01)]);
  };

  return (
    <div
      ref={wrapRef}
      className={`waveform ${onSeek || onSelection ? "interactive" : ""} ${selection ? "selecting" : ""}`}
      style={{ height }}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={() => (drag.current = null)}
      role={onSeek ? "slider" : "img"}
      aria-label={ariaLabel ?? "Audio waveform"}
      aria-valuenow={onSeek ? Math.round(progress * 100) : undefined}
    >
      <canvas ref={canvasRef} style={{ width: "100%", height }} />
      {selection && (
        <>
          <div className="trim-handle" style={{ left: `${selection[0] * 100}%` }} />
          <div className="trim-handle" style={{ left: `${selection[1] * 100}%` }} />
        </>
      )}
    </div>
  );
}
