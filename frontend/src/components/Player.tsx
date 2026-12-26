import { forwardRef, useEffect, useImperativeHandle, useRef, useState, type ReactNode } from "react";
import { Pause, Play } from "lucide-react";
import { formatDuration } from "../api";
import { Waveform } from "./Waveform";

export interface PlayerHandle {
  toggle: () => void;
  pause: () => void;
  play: () => void;
}

interface Props {
  src: string;
  peaks: number[];
  duration?: number;
  compact?: boolean;
  autoPlay?: boolean;
  marks?: number[];
  children?: ReactNode;
  onPlay?: () => void;
}

const RATES = [0.75, 1, 1.25, 1.5];

export const Player = forwardRef<PlayerHandle, Props>(function Player({ src, peaks, duration, compact, autoPlay, marks, children, onPlay }, ref) {
  const audioRef = useRef<HTMLAudioElement>(null);
  const [playing, setPlaying] = useState(false);
  const [time, setTime] = useState(0);
  const [total, setTotal] = useState(duration ?? 0);
  const [rate, setRate] = useState(1);

  useImperativeHandle(ref, () => ({
    toggle: () => {
      const a = audioRef.current;
      if (!a) return;
      if (a.paused) void a.play();
      else a.pause();
    },
    pause: () => audioRef.current?.pause(),
    play: () => void audioRef.current?.play(),
  }));

  useEffect(() => {
    setTime(0);
    setPlaying(false);
    if (duration) setTotal(duration);
  }, [src, duration]);

  useEffect(() => {
    if (audioRef.current) audioRef.current.playbackRate = rate;
  }, [rate]);

  useEffect(() => {
    let raf = 0;
    const tick = () => {
      if (audioRef.current) setTime(audioRef.current.currentTime);
      raf = requestAnimationFrame(tick);
    };
    if (playing) raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [playing]);

  const toggle = () => {
    const a = audioRef.current;
    if (!a) return;
    if (a.paused) void a.play();
    else a.pause();
  };

  const seek = (f: number) => {
    const a = audioRef.current;
    if (!a || !total) return;
    a.currentTime = f * total;
    setTime(a.currentTime);
  };

  return (
    <div className={`player ${compact ? "compact" : ""}`}>
      <audio
        ref={audioRef}
        src={src}
        preload="metadata"
        autoPlay={autoPlay}
        onPlay={() => {
          setPlaying(true);
          onPlay?.();
          document.querySelectorAll("audio").forEach((el) => {
            if (el !== audioRef.current) el.pause();
          });
        }}
        onPause={() => setPlaying(false)}
        onEnded={() => {
          setPlaying(false);
          setTime(0);
        }}
        onLoadedMetadata={(e) => isFinite(e.currentTarget.duration) && setTotal(e.currentTarget.duration)}
      />
      <button className="play-btn" onClick={toggle} aria-label={playing ? "Pause" : "Play"}>
        {playing ? <Pause size={compact ? 16 : 20} /> : <Play size={compact ? 16 : 20} />}
      </button>
      <div className="player-main">
        <Waveform peaks={peaks} progress={total ? time / total : 0} onSeek={seek} height={compact ? 32 : 56} marks={marks} />
        {!compact && (
          <div className="player-meta">
            <span className="mono">
              {formatDuration(time)} / {formatDuration(total)}
            </span>
            <div className="rate-group" role="group" aria-label="Playback speed">
              {RATES.map((r) => (
                <button key={r} className={`chip-btn ${r === rate ? "active" : ""}`} onClick={() => setRate(r)}>
                  {r}×
                </button>
              ))}
            </div>
            <div className="player-actions">{children}</div>
          </div>
        )}
      </div>
      {compact && <span className="mono small muted">{formatDuration(total)}</span>}
      {compact && children}
    </div>
  );
});
