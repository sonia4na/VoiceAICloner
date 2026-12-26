import { useCallback, useEffect, useRef, useState } from "react";
import { api, streamEvents, type DesignPreview, type HistoryItem, type JobEvent } from "../api";
import { computePeaks, pcm16ToFloat, StreamPlayer, unlockAudio } from "./audio";

export interface SegState {
  index: number;
  text: string;
  pause_after_ms: number;
  status: "pending" | "active" | "done";
  duration?: number;
}

export interface JobState {
  running: boolean;
  livePlaying: boolean;
  status: string;
  segments: SegState[];
  peaks: number[];
  generatedSeconds: number;
  seed: number | null;
  error: string | null;
  item: HistoryItem | null;
  preview: DesignPreview | null;
  cancelled: boolean;
}

const EMPTY: JobState = {
  running: false,
  livePlaying: false,
  status: "",
  segments: [],
  peaks: [],
  generatedSeconds: 0,
  seed: null,
  error: null,
  item: null,
  preview: null,
  cancelled: false,
};

const PEAK_WINDOW = 1200;

export function useJobRunner() {
  const [state, setState] = useState<JobState>(EMPTY);
  const ctrlRef = useRef<AbortController | null>(null);
  const playerRef = useRef<StreamPlayer | null>(null);
  const jobIdRef = useRef<string | null>(null);

  const stopPlayback = useCallback(() => {
    playerRef.current?.stop();
    playerRef.current = null;
    setState((s) => ({ ...s, livePlaying: false }));
  }, []);

  const cancel = useCallback(async () => {
    const id = jobIdRef.current;
    stopPlayback();
    if (id) {
      try {
        await api.post(`/jobs/${id}/cancel`);
      } catch {
        /* job may have finished */
      }
    }
  }, [stopPlayback]);

  const reset = useCallback(() => {
    ctrlRef.current?.abort();
    stopPlayback();
    jobIdRef.current = null;
    setState(EMPTY);
  }, [stopPlayback]);

  useEffect(
    () => () => {
      ctrlRef.current?.abort();
      playerRef.current?.stop();
    },
    [],
  );

  /** Must be called directly from a click/keyboard handler (it unlocks audio playback). */
  const run = useCallback(
    async (start: () => Promise<{ id: string }>, opts: { play?: boolean } = {}): Promise<JobState> => {
      const play = opts.play ?? true;
      if (play) unlockAudio();
      ctrlRef.current?.abort();
      playerRef.current?.stop();
      const ctrl = new AbortController();
      ctrlRef.current = ctrl;
      const player = play ? new StreamPlayer() : null;
      playerRef.current = player;
      if (player) player.onEnded = () => setState((s) => ({ ...s, livePlaying: false }));

      let local: JobState = { ...EMPTY, running: true, livePlaying: play, status: "Starting…" };
      const commit = (patch: Partial<JobState>) => {
        local = { ...local, ...patch };
        setState(local);
      };
      commit({});

      let job: { id: string };
      try {
        job = await start();
      } catch (err) {
        player?.stop();
        commit({ running: false, livePlaying: false, status: "", error: err instanceof Error ? err.message : String(err) });
        throw err;
      }
      jobIdRef.current = job.id;

      let segPauses = new Map<number, number>();
      try {
        await streamEvents<JobEvent>(
          `/jobs/${job.id}/events`,
          (ev) => {
            switch (ev.type) {
              case "queued":
                if (ev.position > 0) commit({ status: "Waiting for the current job to finish…" });
                break;
              case "status":
                commit({ status: ev.message });
                break;
              case "plan":
                segPauses = new Map(ev.segments.map((s) => [s.index, s.pause_after_ms]));
                player?.begin(ev.lead_ms);
                commit({
                  status: "Generating…",
                  seed: ev.seed,
                  segments: ev.segments.map((s) => ({ ...s, status: "pending" })),
                });
                break;
              case "segment_start":
                commit({ segments: local.segments.map((s) => (s.index === ev.index ? { ...s, status: "active" } : s)) });
                break;
              case "audio": {
                const samples = pcm16ToFloat(ev.pcm);
                player?.push(samples);
                const peaks = computePeaks(samples, Math.max(1, Math.round(samples.length / PEAK_WINDOW)));
                const max = samples.reduce((m, v) => Math.max(m, Math.abs(v)), 0);
                commit({
                  peaks: [...local.peaks, ...peaks.map((p) => p * max)],
                  generatedSeconds: local.generatedSeconds + samples.length / 24000,
                });
                break;
              }
              case "segment_done":
                player?.pause(segPauses.get(ev.index) ?? 0);
                commit({ segments: local.segments.map((s) => (s.index === ev.index ? { ...s, status: "done", duration: ev.duration } : s)) });
                break;
              case "done":
                player?.finish();
                commit({ running: false, status: "", item: ev.item ?? null, preview: ev.preview ?? null });
                break;
              case "error":
                player?.stop();
                commit({ running: false, livePlaying: false, status: "", error: ev.message });
                break;
              case "cancelled":
                player?.stop();
                commit({ running: false, livePlaying: false, status: "", cancelled: true });
                break;
            }
          },
          ctrl.signal,
        );
      } catch (err) {
        if (!ctrl.signal.aborted) commit({ running: false, livePlaying: false, error: err instanceof Error ? err.message : String(err) });
      }
      if (local.running && !ctrl.signal.aborted) commit({ running: false });
      return local;
    },
    [],
  );

  return { state, run, cancel, reset, stopPlayback };
}
