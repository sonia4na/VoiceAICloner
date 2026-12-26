export const SR = 24000;

let sharedCtx: AudioContext | null = null;

export function audioContext(): AudioContext {
  if (!sharedCtx || sharedCtx.state === "closed") sharedCtx = new AudioContext({ latencyHint: "playback" });
  return sharedCtx;
}

/** Call synchronously inside a click handler so playback is allowed to start later. */
export function unlockAudio(): void {
  const ctx = audioContext();
  if (ctx.state === "suspended") void ctx.resume();
}

export async function resample(samples: Float32Array, from: number, to: number = SR): Promise<Float32Array> {
  if (from === to || samples.length === 0) return samples;
  const length = Math.max(1, Math.round((samples.length * to) / from));
  const offline = new OfflineAudioContext(1, length, to);
  const buffer = offline.createBuffer(1, samples.length, from);
  buffer.copyToChannel(samples as Float32Array<ArrayBuffer>, 0);
  const src = offline.createBufferSource();
  src.buffer = buffer;
  src.connect(offline.destination);
  src.start();
  const rendered = await offline.startRendering();
  return rendered.getChannelData(0).slice();
}

/** Decode any format the browser understands (wav, mp3, m4a, ogg, webm, flac) into mono 24 kHz. */
export async function decodeToMono(data: ArrayBuffer): Promise<Float32Array> {
  const ctx = audioContext();
  let buf: AudioBuffer;
  try {
    buf = await ctx.decodeAudioData(data.slice(0));
  } catch {
    throw new Error("This file couldn't be read as audio. Try a WAV, MP3, M4A or OGG file.");
  }
  const mono = new Float32Array(buf.length);
  for (let c = 0; c < buf.numberOfChannels; c++) {
    const ch = buf.getChannelData(c);
    for (let i = 0; i < ch.length; i++) mono[i] += ch[i] / buf.numberOfChannels;
  }
  return resample(mono, buf.sampleRate, SR);
}

export function encodeWav(samples: Float32Array, sampleRate: number = SR): Blob {
  const buffer = new ArrayBuffer(44 + samples.length * 2);
  const view = new DataView(buffer);
  const writeStr = (offset: number, s: string) => {
    for (let i = 0; i < s.length; i++) view.setUint8(offset + i, s.charCodeAt(i));
  };
  writeStr(0, "RIFF");
  view.setUint32(4, 36 + samples.length * 2, true);
  writeStr(8, "WAVE");
  writeStr(12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  writeStr(36, "data");
  view.setUint32(40, samples.length * 2, true);
  let offset = 44;
  for (let i = 0; i < samples.length; i++, offset += 2) {
    const s = Math.max(-1, Math.min(1, samples[i]));
    view.setInt16(offset, s < 0 ? s * 0x8000 : s * 0x7fff, true);
  }
  return new Blob([buffer], { type: "audio/wav" });
}

export function pcm16ToFloat(b64: string): Float32Array {
  const bin = atob(b64);
  const n = bin.length >> 1;
  const out = new Float32Array(n);
  for (let i = 0; i < n; i++) {
    let v = bin.charCodeAt(2 * i) | (bin.charCodeAt(2 * i + 1) << 8);
    if (v >= 0x8000) v -= 0x10000;
    out[i] = v / 32768;
  }
  return out;
}

export function computePeaks(samples: Float32Array, n: number): number[] {
  if (samples.length === 0) return [];
  const size = Math.max(1, Math.floor(samples.length / n));
  const out: number[] = [];
  let top = 1e-6;
  for (let i = 0; i < samples.length; i += size) {
    let m = 0;
    const end = Math.min(samples.length, i + size);
    for (let j = i; j < end; j++) {
      const a = Math.abs(samples[j]);
      if (a > m) m = a;
    }
    out.push(m);
    if (m > top) top = m;
  }
  return out.map((v) => v / top);
}

/** Start/end (in samples) of the region that contains sound, with a little padding. */
export function speechBounds(samples: Float32Array, sr: number = SR): [number, number] {
  const frame = Math.round(sr * 0.01);
  const frames = Math.floor(samples.length / frame);
  if (frames === 0) return [0, samples.length];
  const rms = new Float32Array(frames);
  let maxRms = 1e-9;
  for (let f = 0; f < frames; f++) {
    let s = 0;
    for (let i = f * frame; i < (f + 1) * frame; i++) s += samples[i] * samples[i];
    rms[f] = Math.sqrt(s / frame);
    if (rms[f] > maxRms) maxRms = rms[f];
  }
  const threshold = Math.max(maxRms * 0.01, 0.003);
  let first = 0;
  while (first < frames && rms[first] < threshold) first++;
  let last = frames - 1;
  while (last > first && rms[last] < threshold) last--;
  if (first >= frames) return [0, samples.length];
  const pad = Math.round(sr * 0.08);
  return [Math.max(0, first * frame - pad), Math.min(samples.length, (last + 1) * frame + pad)];
}

/** Plays PCM chunks as they arrive, honouring pauses between segments. */
export class StreamPlayer {
  private ctx = audioContext();
  private gain: GainNode;
  private nextTime = 0;
  private sources = new Set<AudioBufferSourceNode>();
  private finished = false;
  private stopped = false;
  private startTime = 0;
  private scheduledSeconds = 0;
  onEnded?: () => void;

  constructor() {
    this.gain = this.ctx.createGain();
    this.gain.connect(this.ctx.destination);
  }

  begin(leadMs = 0): void {
    if (this.ctx.state === "suspended") void this.ctx.resume();
    this.startTime = this.ctx.currentTime + 0.3;
    this.nextTime = this.startTime + leadMs / 1000;
  }

  push(samples: Float32Array): void {
    if (this.stopped || samples.length === 0) return;
    const buffer = this.ctx.createBuffer(1, samples.length, SR);
    buffer.copyToChannel(samples as Float32Array<ArrayBuffer>, 0);
    const src = this.ctx.createBufferSource();
    src.buffer = buffer;
    src.connect(this.gain);
    const now = this.ctx.currentTime;
    if (this.nextTime < now + 0.05) this.nextTime = now + 0.12;
    src.start(this.nextTime);
    this.nextTime += buffer.duration;
    this.scheduledSeconds += buffer.duration;
    this.sources.add(src);
    src.onended = () => {
      this.sources.delete(src);
      this.checkEnded();
    };
  }

  pause(ms: number): void {
    this.nextTime += ms / 1000;
  }

  finish(): void {
    this.finished = true;
    this.checkEnded();
  }

  get position(): number {
    return Math.max(0, this.ctx.currentTime - this.startTime);
  }

  get playing(): boolean {
    return !this.stopped && (!this.finished || this.sources.size > 0);
  }

  stop(): void {
    this.stopped = true;
    for (const s of this.sources) {
      try {
        s.stop();
      } catch {
        /* already stopped */
      }
    }
    this.sources.clear();
    this.gain.disconnect();
  }

  private checkEnded(): void {
    if (this.finished && this.sources.size === 0 && !this.stopped) {
      this.stopped = true;
      this.onEnded?.();
    }
  }
}

const WORKLET = `
class RecorderProcessor extends AudioWorkletProcessor {
  process(inputs) {
    const ch = inputs[0] && inputs[0][0];
    if (ch) this.port.postMessage(ch.slice(0));
    return true;
  }
}
registerProcessor("vac-recorder", RecorderProcessor);
`;

/** Captures raw microphone PCM (no lossy codec) and exposes a live level meter. */
export class Recorder {
  private stream: MediaStream | null = null;
  private ctx: AudioContext | null = null;
  private analyser: AnalyserNode | null = null;
  private node: AudioWorkletNode | null = null;
  private chunks: Float32Array[] = [];
  private recording = false;
  private meterBuf = new Float32Array(2048);
  sampleRate = 48000;

  static async microphones(): Promise<MediaDeviceInfo[]> {
    const all = await navigator.mediaDevices.enumerateDevices();
    return all.filter((d) => d.kind === "audioinput");
  }

  async open(deviceId?: string): Promise<void> {
    this.close();
    this.stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        deviceId: deviceId ? { exact: deviceId } : undefined,
        channelCount: 1,
        echoCancellation: false,
        noiseSuppression: false,
        autoGainControl: false,
      },
    });
    this.ctx = new AudioContext();
    this.sampleRate = this.ctx.sampleRate;
    const url = URL.createObjectURL(new Blob([WORKLET], { type: "application/javascript" }));
    await this.ctx.audioWorklet.addModule(url);
    URL.revokeObjectURL(url);
    const source = this.ctx.createMediaStreamSource(this.stream);
    this.analyser = this.ctx.createAnalyser();
    this.analyser.fftSize = 2048;
    this.node = new AudioWorkletNode(this.ctx, "vac-recorder");
    this.node.port.onmessage = (e: MessageEvent<Float32Array>) => {
      if (this.recording) this.chunks.push(e.data);
    };
    const mute = this.ctx.createGain();
    mute.gain.value = 0;
    source.connect(this.analyser);
    source.connect(this.node);
    this.node.connect(mute);
    mute.connect(this.ctx.destination);
  }

  get isOpen(): boolean {
    return this.stream !== null;
  }

  /** Current input level in dBFS (about -60 silent, -6 loud). */
  level(): number {
    if (!this.analyser) return -100;
    this.analyser.getFloatTimeDomainData(this.meterBuf);
    let s = 0;
    for (let i = 0; i < this.meterBuf.length; i++) s += this.meterBuf[i] * this.meterBuf[i];
    return 20 * Math.log10(Math.sqrt(s / this.meterBuf.length) + 1e-9);
  }

  start(): void {
    this.chunks = [];
    this.recording = true;
  }

  get seconds(): number {
    let n = 0;
    for (const c of this.chunks) n += c.length;
    return n / this.sampleRate;
  }

  async stop(): Promise<Float32Array> {
    this.recording = false;
    let n = 0;
    for (const c of this.chunks) n += c.length;
    const out = new Float32Array(n);
    let o = 0;
    for (const c of this.chunks) {
      out.set(c, o);
      o += c.length;
    }
    this.chunks = [];
    return resample(out, this.sampleRate, SR);
  }

  close(): void {
    this.recording = false;
    this.stream?.getTracks().forEach((t) => t.stop());
    this.stream = null;
    void this.ctx?.close();
    this.ctx = null;
    this.analyser = null;
    this.node = null;
  }
}
