/** Live video through Media Source Extensions: the compatibility engine for pages WebCodecs won't run on (plain http).
 *
 * The phone's H.264 is repackaged as fragmented MP4 (fmp4.ts), appended to a MediaSource that a hidden <video>
 * plays, and every new picture is copied onto the same canvas the WebCodecs engine draws on, so input mapping and
 * the rest of the page don't know the difference. It never lets playback fall behind: when it does, it jumps to the
 * newest picture. Expect a little more delay than WebCodecs, which has no player in the way. */
import { codecFromSps, splitNalus } from "./annexb.ts";
import { annexbToAvcc, fragment, initSegment, TIMESCALE } from "./fmp4.ts";

export interface MseOptions {
  canvas: HTMLCanvasElement;
  /** A new picture was drawn. */
  onPicture(): void;
  /** Playback broke. The caller drops this object and builds a new one at the next key frame. */
  onFailure(): void;
}

/** Playback this far behind the newest picture jumps forward to it. */
const MAX_LAG_S = 0.25;
/** How much already-played video stays buffered. */
const KEEP_S = 3;
/** A frame is never counted as longer than this, so a still screen doesn't leave a gap that playback sits through. */
const MAX_FRAME_TICKS = TIMESCALE / 10;
const FIRST_FRAME_TICKS = TIMESCALE / 30;
/** More fragments than this waiting to be appended means the browser can't keep up: skip to the next key frame. */
const QUEUE_LIMIT = 60;

const join = (parts: Uint8Array[]): Uint8Array => {
  if (parts.length === 1) return parts[0];
  const out = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
  let at = 0;
  for (const p of parts) {
    out.set(p, at);
    at += p.length;
  }
  return out;
};

export class MsePlayback {
  private o: MseOptions;
  private video: HTMLVideoElement;
  private source: MediaSource;
  private url: string;
  private buffer: SourceBuffer | null = null;
  private queue: Uint8Array[] = [];
  private closed = false;
  private failed = false;
  private sawKey = false;
  private sequence = 0;
  private baseTime = 0;
  private lastPtsUs: number | null = null;
  private raf = 0;
  private drawnFrames = -1;
  private drawnTime = -1;
  private pictures = 0;
  /** Media time received but not yet buffered, in timescale ticks: waiting in the queue, and in the append now in flight. */
  private queuedTicks = 0;
  private appendingTicks = 0;

  constructor(opts: MseOptions, config: Uint8Array) {
    this.o = opts;
    const nalus = splitNalus(config);
    const sps = nalus.find((n) => n.length > 3 && (n[0] & 0x1f) === 7);
    const pps = nalus.find((n) => n.length > 0 && (n[0] & 0x1f) === 8);
    if (!sps || !pps) throw new Error("the codec config has no SPS and PPS");
    const mime = `video/mp4; codecs="${codecFromSps(sps)}"`;
    if (!MediaSource.isTypeSupported(mime)) throw new Error(`this browser can't play ${mime}`);

    const video = document.createElement("video");
    video.muted = true;
    video.autoplay = true;
    video.playsInline = true;
    // On the page but invisible: a video that isn't laid out can stop being presented.
    video.style.cssText = "position:fixed;left:0;top:0;width:2px;height:2px;opacity:0.01;pointer-events:none;z-index:-1";
    video.setAttribute("aria-hidden", "true");
    video.addEventListener("error", () => this.fail());
    document.body.appendChild(video);
    this.video = video;

    this.source = new MediaSource();
    this.url = URL.createObjectURL(this.source);
    this.source.addEventListener(
      "sourceopen",
      () => {
        if (this.closed) return;
        try {
          const sb = this.source.addSourceBuffer(mime);
          sb.mode = "sequence"; // frames follow one another; their own clocks don't matter
          sb.addEventListener("updateend", () => this.afterAppend());
          sb.addEventListener("error", () => this.fail());
          this.buffer = sb;
          this.queue.unshift(initSegment(sps, pps));
          this.pump();
        } catch {
          this.fail();
        }
      },
      { once: true },
    );
    video.src = this.url;
    this.raf = requestAnimationFrame(() => this.paint());
  }

  /** One frame from the phone, in Annex B. Frames before the first key frame are of no use and are dropped. */
  push(key: boolean, ptsUs: number, data: Uint8Array): void {
    if (this.closed || this.failed) return;
    if (key) this.sawKey = true;
    if (!this.sawKey) return;
    const sample = annexbToAvcc(data);
    if (!sample.length) return;
    if (this.queue.length > QUEUE_LIMIT) {
      this.queue = []; // the browser is behind: start over at the next key frame
      this.queuedTicks = 0;
      this.sawKey = false;
      this.lastPtsUs = null;
      if (!key) return;
      this.sawKey = true;
    }
    const gap = this.lastPtsUs === null ? FIRST_FRAME_TICKS : Math.round(((ptsUs - this.lastPtsUs) * TIMESCALE) / 1e6);
    const duration = Math.max(1, Math.min(MAX_FRAME_TICKS, gap));
    this.lastPtsUs = ptsUs;
    this.queue.push(fragment({ sequence: ++this.sequence, baseTime: this.baseTime, duration, key, sample }));
    this.baseTime += duration;
    this.queuedTicks += duration;
    this.pump();
  }

  /** How far the playhead is behind the newest picture received, in milliseconds, counting pictures still queued
   *  or being appended. Null before the first picture reaches the canvas. */
  get bufferMs(): number | null {
    const sb = this.buffer;
    if (!sb || this.closed || !this.pictures) return null;
    const n = sb.buffered.length;
    const buffered = n ? sb.buffered.end(n - 1) - this.video.currentTime : 0;
    const waiting = (this.queuedTicks + this.appendingTicks) / TIMESCALE;
    return Math.max(0, Math.round((Math.max(0, buffered) + waiting) * 1000));
  }

  close(): void {
    if (this.closed) return;
    this.closed = true;
    cancelAnimationFrame(this.raf);
    this.queue = [];
    try {
      this.video.pause();
      this.video.removeAttribute("src");
      this.video.load();
    } catch {
      /* already torn down */
    }
    this.video.remove();
    URL.revokeObjectURL(this.url);
  }

  private fail(): void {
    if (this.closed || this.failed) return;
    this.failed = true;
    this.o.onFailure();
  }

  private pump(): void {
    const sb = this.buffer;
    if (!sb || sb.updating || this.closed || this.failed || !this.queue.length) return;
    const chunk = join(this.queue);
    this.queue = [];
    this.appendingTicks = this.queuedTicks;
    this.queuedTicks = 0;
    try {
      sb.appendBuffer(chunk as BufferSource);
    } catch {
      this.fail();
    }
  }

  /** After each append: keep playing, stay at the live edge, and stop the buffer piling up. */
  private afterAppend(): void {
    const sb = this.buffer;
    if (!sb || this.closed || this.failed) return;
    this.appendingTicks = 0; // what was in flight is now in the buffered range
    const v = this.video;
    if (v.paused) v.play().catch(() => {});
    const n = sb.buffered.length;
    if (n && !sb.updating) {
      const start = sb.buffered.start(0);
      const end = sb.buffered.end(n - 1);
      if (end - v.currentTime > MAX_LAG_S) v.currentTime = Math.max(start, end - 0.03);
      if (v.currentTime - start > KEEP_S + 1) {
        try {
          sb.remove(start, v.currentTime - KEEP_S);
          return; // updateend follows, and appends whatever is waiting
        } catch {
          /* try again after the next append */
        }
      }
    }
    this.pump();
  }

  /** Copy each new picture onto the canvas. */
  private paint(): void {
    if (this.closed) return;
    this.raf = requestAnimationFrame(() => this.paint());
    const v = this.video;
    if (v.readyState < 2 || !v.videoWidth) return;
    const q = typeof v.getVideoPlaybackQuality === "function" ? v.getVideoPlaybackQuality().totalVideoFrames : -1;
    if (q >= 0 ? q === this.drawnFrames : v.currentTime === this.drawnTime) return; // nothing new to show
    this.drawnFrames = q;
    this.drawnTime = v.currentTime;
    const c = this.o.canvas;
    const ctx = c.getContext("2d");
    if (!ctx || !c.width || !c.height) return;
    ctx.drawImage(v, 0, 0, c.width, c.height);
    this.pictures++;
    this.o.onPicture();
  }
}
