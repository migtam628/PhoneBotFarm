/** The browser end of a live phone screen: a WebSocket in, WebCodecs out, a canvas to look at.
 *
 * Latency is the whole point of this file, so it never queues. Frames are decoded as they arrive; if the
 * decoder falls behind, deltas are dropped until the next key frame (the picture freezes for a moment
 * instead of running late); and only the newest decoded frame is painted. */
import { codecFromSps, splitNalus, withConfig } from "./annexb.ts";
import { MsePlayback } from "./mse.ts";
import { parseEvent, parseFrame, pingMsg } from "./protocol.ts";
import type { Frame, StreamEvent } from "./protocol.ts";

export type PlayerState = "connecting" | "live" | "waiting" | "closed" | "unsupported";

export interface PlayerOptions {
  url: string;
  canvas: HTMLCanvasElement;
  onState(s: PlayerState, detail?: string): void;
  onStats(s: StreamStats): void;
  onEvent(e: StreamEvent): void;
  /** The picture's size, first and again whenever the phone turns. */
  onSize?(width: number, height: number): void;
}

/** How the browser will decode the phone's video. WebCodecs is the fast path, but only exists on https pages (and
 * localhost). Media Source Extensions work on any page, with a little more delay: the compatibility path. */
export type Engine = "webcodecs" | "mse";

/** What the player reports once a second. `bufferMs` is only known to the compatibility engine. `dropped` counts the
 * pictures thrown away in that second because the decoder had fallen behind (the sign of an overloaded browser,
 * which a low `fps` is not: a phone showing a still screen sends few pictures). */
export interface StreamStats {
  fps: number;
  dropped: number;
  rttMs: number | null;
  engine: Engine;
  bufferMs: number | null;
}

/** The frame rate in words: a screen that is not changing sends no frames, which is not the same as a stream that is down. */
export function describeFrames(fps: number): string {
  if (fps <= 0) return "no new frames";
  return `${fps} frame${fps === 1 ? "" : "s"} a second`;
}

/** The engine in words a person can use when they say how the picture feels. */
export function describeVideo(engine: Engine, bufferMs: number | null): string {
  if (engine === "webcodecs") return "fast video";
  return bufferMs == null ? "compatibility video" : `compatibility video, ${bufferMs} ms buffered`;
}

export interface BrowserEnv {
  isSecureContext: boolean;
  hasVideoDecoder: boolean;
  /** Media Source Extensions that can play H.264. Left out, it counts as absent. */
  hasMediaSource?: boolean;
}

export function browserEnv(): BrowserEnv {
  return {
    isSecureContext: window.isSecureContext,
    hasVideoDecoder: typeof VideoDecoder !== "undefined",
    hasMediaSource: typeof MediaSource !== "undefined" && MediaSource.isTypeSupported('video/mp4; codecs="avc1.42E01E"'),
  };
}

/** Which engine plays live video here, or the plain-words reason there isn't one (the page falls back to screenshots). */
export function streamSupport(env: BrowserEnv): { ok: boolean; message: string; engine: Engine | null } {
  if (env.isSecureContext && env.hasVideoDecoder) return { ok: true, message: "", engine: "webcodecs" };
  if (env.hasMediaSource) return { ok: true, message: "", engine: "mse" };
  if (!env.isSecureContext)
    return {
      ok: false,
      engine: null,
      message:
        "Live video needs a secure page (https). Open the dashboard through its https address, or use pf-view for full-speed control.",
    };
  return {
    ok: false,
    engine: null,
    message: "This browser can't decode live video. Use a current Chrome, Edge or Safari, or use pf-view.",
  };
}

/** Reasons and close codes where trying again would only fail the same way. */
const FINAL_CODES = new Set([4401, 4403, 4404]);
const FINAL_REASONS = new Set(["warm", "jar-missing", "version"]);

export function shouldReconnect(code: number, reason: string): boolean {
  return !FINAL_CODES.has(code) && !FINAL_REASONS.has(reason);
}

/** Times in a row the phone's server may fail to start, with no picture between, before the page stops retrying
 *  and says why (it then shows screenshots, which work on any phone). */
export const MAX_START_FAILS = 3;

/** Only for a phone that has never shown a picture here: one that played before may just be restarting, and the page
 *  has no screenshot view to fall back to once video was live, so it keeps trying. */
export function shouldGiveUp(reason: string, startFails: number, everPainted = false): boolean {
  return !everPainted && reason === "start-failed" && startFails >= MAX_START_FAILS;
}

/** What the page says while it waits to reconnect and the server gave no reason of its own. */
export const RECONNECTING = "Reconnecting…";

/** A reason from the server, ended with a full stop when it has none, so it reads right in a sentence. */
export function asSentence(text: string): string {
  const t = text.trim();
  return t && !/[.!?…]$/.test(t) ? `${t}.` : t;
}

/** Wait before reconnect attempt number `attempt` (0 is the first retry): 0.5 s, doubling, up to 5 s. */
export function backoffMs(attempt: number): number {
  return Math.min(5000, 500 * 2 ** Math.max(0, attempt));
}

/** Plain words for a stream that has ended for good. The server's own sentence is used when it has one. */
export function closedText(code: number, reason: string, detail: string): string {
  if (code === 4401) return "You've been signed out. Sign in again to see the phone.";
  if (code === 4403) return "The dashboard was opened from a different address. Reload the page from the usual one.";
  if (code === 4404) return "That phone isn't available.";
  if (reason === "warm") return "Too warm to stream. It starts again when the phone cools down.";
  if (reason === "jar-missing") return "The live-video helper isn't installed on the host. Run the installer again.";
  if (reason === "version") return "The live-video helper on the host is the wrong version. Run the installer again, then reload.";
  return detail || "The live view ended.";
}

/** Decoder failures in a row, with no picture painted between them, before the player stops rebuilding in place. */
export const MAX_DECODER_FAILS = 3;

export const DECODE_FAILED_MESSAGE =
  "This browser couldn't decode the phone's video. Use a current Chrome, Edge or Safari, or use pf-view.";

export type DecoderFailureAction = "recover" | "reconnect" | "unsupported";

/** What to do after the decoder fails. A browser that has never shown a picture from this stream cannot decode it,
 * and the page should fall back to screenshots; one that has shown pictures gets a fresh connection instead. */
export function afterDecoderFailure(failsSincePicture: number, everPainted: boolean): DecoderFailureAction {
  if (failsSincePicture < MAX_DECODER_FAILS) return "recover";
  return everPainted ? "reconnect" : "unsupported";
}

/** Delta frames are dropped once this many are waiting to be decoded. */
const QUEUE_LIMIT = 3;
const PING_EVERY_MS = 2000;

export class StreamPlayer {
  private o: PlayerOptions;
  private ws: WebSocket | null = null;
  private engine: Engine = "webcodecs";
  private decoder: VideoDecoder | null = null;
  private mse: MsePlayback | null = null;
  private mseConfig: Uint8Array | null = null;
  private config: Uint8Array | null = null;
  private needKey = true;
  private newest: VideoFrame | null = null;
  private raf = 0;
  private painted = 0;
  private dropped = 0;
  private fellBehind = false;
  private timers: number[] = [];
  private retry = 0;
  private startFails = 0;
  private retryTimer = 0;
  private stopped = true;
  private state: PlayerState | "" = "";
  private closedEvent: { reason: string; detail: string } | null = null;
  private serverState = "";
  private pings = new Map<number, number>();
  private pingN = 0;
  private rtt: number | null = null;
  private gotFrame = false;
  private everPainted = false;
  private decoderFails = 0;

  constructor(opts: PlayerOptions) {
    this.o = opts;
  }

  start(): void {
    if (!this.stopped) return;
    this.stopped = false;
    const support = streamSupport(browserEnv());
    if (!support.ok || !support.engine) {
      this.setState("unsupported", support.message);
      return;
    }
    this.engine = support.engine;
    this.retry = 0;
    this.everPainted = false;
    this.decoderFails = 0;
    this.connect();
    this.timers.push(
      window.setInterval(() => this.ping(), PING_EVERY_MS),
      window.setInterval(() => this.report(), 1000),
    );
  }

  stop(): void {
    this.stopped = true;
    for (const t of this.timers) window.clearInterval(t);
    this.timers = [];
    window.clearTimeout(this.retryTimer);
    cancelAnimationFrame(this.raf);
    this.raf = 0;
    const ws = this.ws;
    this.ws = null;
    if (ws) {
      ws.onopen = ws.onmessage = ws.onclose = ws.onerror = null;
      ws.close();
    }
    this.dropDecoder();
    this.state = "";
  }

  /** Send an input message (built with the helpers in protocol.ts). Quietly dropped while not connected. */
  send(msg: string): void {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) this.ws.send(msg);
  }

  private setState(s: PlayerState, detail?: string): void {
    if (s === this.state && !detail) return;
    this.state = s;
    this.o.onState(s, detail);
  }

  private connect(): void {
    if (this.stopped) return;
    this.closedEvent = null;
    this.serverState = "";
    this.gotFrame = false;
    this.needKey = true;
    this.config = null;
    this.setState("connecting");
    const ws = new WebSocket(this.o.url);
    ws.binaryType = "arraybuffer";
    this.ws = ws;
    ws.onmessage = (m) => {
      if (this.ws !== ws) return;
      if (typeof m.data === "string") this.onText(m.data);
      else this.onBinary(m.data as ArrayBuffer);
    };
    ws.onclose = (e) => {
      if (this.ws !== ws || this.stopped) return;
      this.ws = null;
      this.dropDecoder();
      const reason = this.closedEvent?.reason ?? "";
      this.startFails = reason === "start-failed" && !this.gotFrame ? this.startFails + 1 : 0;
      if (!shouldReconnect(e.code, reason) || shouldGiveUp(reason, this.startFails, this.everPainted)) {
        this.setState("closed", closedText(e.code, reason, this.closedEvent?.detail ?? ""));
        return;
      }
      this.setState("waiting", this.closedEvent?.detail || RECONNECTING);
      this.retryTimer = window.setTimeout(() => this.connect(), backoffMs(this.retry++));
    };
    ws.onerror = () => {}; // onclose follows and does the work
  }

  private onText(text: string): void {
    const e = parseEvent(text);
    if (!e) return;
    if (e.t === "closed") this.closedEvent = { reason: e.reason, detail: e.detail };
    else if (e.t === "status") {
      this.serverState = e.state;
      if (e.state === "waiting") this.setState("waiting", "Waiting for the phone…");
      else if (e.state === "running" && this.gotFrame) this.setState("live");
    } else if (e.t === "pong") {
      const sent = this.pings.get(e.n);
      if (sent !== undefined) {
        this.rtt = Math.round(performance.now() - sent);
        this.pings.delete(e.n);
      }
    }
    this.o.onEvent(e);
  }

  private onBinary(buf: ArrayBuffer): void {
    let f: Frame;
    try {
      f = parseFrame(buf);
    } catch {
      return; // a corrupt frame: wait for the next key frame
    }
    if (f.kind === "session") {
      const c = this.o.canvas;
      if (c.width !== f.width || c.height !== f.height) {
        c.width = f.width;
        c.height = f.height;
      }
      this.o.onSize?.(f.width, f.height);
      return;
    }
    if (f.kind === "config") {
      this.config = f.data;
      this.configure();
      return;
    }
    if (this.engine === "mse") {
      if (!this.mse && f.kind === "key" && this.config && !this.stopped) this.configureMse(); // rebuild after a failure
      this.mse?.push(f.kind === "key", f.ptsUs, f.data);
      return;
    }
    let dec = this.decoder;
    if (!dec && f.kind === "key" && this.config && !this.stopped) {
      this.configure(); // a failure left no decoder: rebuild it from the cached config, and let this key frame start it
      dec = this.decoder;
    }
    if (!dec || dec.state !== "configured" || !this.config) return;
    if (f.kind === "delta") {
      if (this.needKey) {
        if (this.fellBehind) this.dropped++;
        return;
      }
      if (dec.decodeQueueSize > QUEUE_LIMIT) {
        this.needKey = true; // fell behind: skip to the next key frame rather than run late
        this.fellBehind = true;
        this.dropped++;
        return;
      }
    }
    const key = f.kind === "key";
    try {
      dec.decode(
        new EncodedVideoChunk({
          type: key ? "key" : "delta",
          timestamp: f.ptsUs,
          data: key ? withConfig(this.config, f.data) : f.data,
        }),
      );
      if (key) {
        this.needKey = false;
        this.fellBehind = false;
      }
    } catch {
      this.onDecoderFailure();
    }
  }

  /** Start the compatibility engine on this codec config. The same config again (a resync) changes nothing. */
  private configureMse(): void {
    const config = this.config;
    if (!config) return;
    if (this.mse && this.mseConfig && this.mseConfig.length === config.length && this.mseConfig.every((b, i) => b === config[i])) return;
    this.dropDecoder();
    try {
      const made: MsePlayback = new MsePlayback(
        {
          canvas: this.o.canvas,
          onPicture: () => {
            if (this.mse === made) this.picturePainted();
          },
          onFailure: () => {
            if (this.mse === made) this.onDecoderFailure();
          },
        },
        config,
      );
      this.mse = made;
      this.mseConfig = Uint8Array.from(config);
    } catch {
      this.onDecoderFailure();
    }
  }

  private configure(): void {
    if (this.engine === "mse") {
      this.configureMse();
      return;
    }
    const config = this.config;
    if (!config) return;
    const sps = splitNalus(config).find((n) => n.length > 3 && (n[0] & 0x1f) === 7);
    if (!sps) {
      this.onDecoderFailure();
      return;
    }
    this.dropDecoder();
    let dec: VideoDecoder | null = null;
    try {
      const made: VideoDecoder = new VideoDecoder({
        output: (frame) => this.onDecoded(frame),
        error: () => {
          if (this.decoder === made) this.onDecoderFailure(); // not a decoder we already let go of
        },
      });
      dec = made;
      made.configure({ codec: codecFromSps(sps), optimizeForLatency: true });
      this.decoder = made;
      this.needKey = true;
    } catch {
      try {
        dec?.close();
      } catch {
        /* already closed */
      }
      this.onDecoderFailure();
    }
  }

  /** The decoder is gone, or could not be built. Count it, then rebuild at the next key frame, start the connection
   * over, or give up so the page falls back to screenshots. */
  private onDecoderFailure(): void {
    this.dropDecoder();
    this.needKey = true;
    this.decoderFails++;
    const action = afterDecoderFailure(this.decoderFails, this.everPainted);
    if (action === "unsupported") {
      this.stop();
      this.setState("unsupported", DECODE_FAILED_MESSAGE);
    } else if (action === "reconnect") {
      this.decoderFails = 0;
      this.ws?.close(); // onclose follows: back off, then a fresh session with a fresh configuration
    }
    // "recover": onBinary rebuilds the decoder at the next key frame
  }

  private dropDecoder(): void {
    this.mse?.close();
    this.mse = null;
    this.mseConfig = null;
    const d = this.decoder;
    this.decoder = null;
    if (d && d.state !== "closed") {
      try {
        d.close();
      } catch {
        /* already closed */
      }
    }
    if (this.newest) {
      this.newest.close();
      this.newest = null;
    }
  }

  private onDecoded(frame: VideoFrame): void {
    this.newest?.close(); // a frame nobody saw is a frame we were too slow for; show the newest instead
    this.newest = frame;
    if (!this.raf) this.raf = requestAnimationFrame(() => this.paint());
  }

  private paint(): void {
    this.raf = 0;
    const frame = this.newest;
    this.newest = null;
    if (!frame || this.stopped) {
      frame?.close();
      return;
    }
    const c = this.o.canvas;
    const ctx = c.getContext("2d");
    if (ctx) ctx.drawImage(frame, 0, 0, c.width, c.height);
    frame.close();
    this.picturePainted();
  }

  /** A picture is on the canvas, from either engine. */
  private picturePainted(): void {
    this.painted++;
    this.decoderFails = 0;
    this.everPainted = true;
    if (!this.gotFrame) {
      this.gotFrame = true;
      this.retry = 0; // a working stream earns a fresh backoff
      this.startFails = 0;
      this.setState(this.serverState === "waiting" ? "waiting" : "live");
    } else if (this.state === "waiting" && this.serverState === "running") this.setState("live");
  }

  private ping(): void {
    if (!this.ws || this.ws.readyState !== WebSocket.OPEN) return;
    const n = ++this.pingN;
    this.pings.set(n, performance.now());
    if (this.pings.size > 8) this.pings.delete(this.pings.keys().next().value as number);
    this.send(pingMsg(n));
  }

  private report(): void {
    const fps = this.painted;
    const dropped = this.dropped;
    this.painted = 0;
    this.dropped = 0;
    this.o.onStats({ fps, dropped, rttMs: this.rtt, engine: this.engine, bufferMs: this.mse?.bufferMs ?? null });
  }
}
