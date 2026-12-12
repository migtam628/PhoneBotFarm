// The compatibility engine against a fake browser: MediaSource, SourceBuffer, <video> and the frame clock are
// stand-ins, so what is checked is the engine's own bookkeeping (what is queued, appended and buffered).
import test from "node:test";
import assert from "node:assert/strict";
import { MsePlayback } from "../src/stream/mse.ts";

const g = globalThis as unknown as Record<string, unknown>;

type Listener = (e?: unknown) => void;

class Events {
  listeners = new Map<string, Listener[]>();
  addEventListener(type: string, fn: Listener): void {
    this.listeners.set(type, [...(this.listeners.get(type) ?? []), fn]);
  }
  fire(type: string): void {
    for (const fn of this.listeners.get(type) ?? []) fn();
  }
}

class FakeSourceBuffer extends Events {
  mode = "";
  updating = false;
  appended: Uint8Array[] = [];
  ranges: Array<[number, number]> = [];
  get buffered() {
    const r = this.ranges;
    return { length: r.length, start: (i: number) => r[i][0], end: (i: number) => r[i][1] };
  }
  appendBuffer(d: Uint8Array): void {
    this.appended.push(d);
    this.updating = true;
  }
  remove(): void {
    this.updating = true;
  }
  /** The browser finishes the append (or remove) in flight; `end` is where the buffered range now stops. */
  finish(end: number | null): void {
    this.updating = false;
    this.ranges = end === null ? [] : [[0, end]];
    this.fire("updateend");
  }
}

class FakeMediaSource extends Events {
  static last: FakeMediaSource;
  static isTypeSupported(): boolean {
    return true;
  }
  sb = new FakeSourceBuffer();
  constructor() {
    super();
    FakeMediaSource.last = this;
  }
  addSourceBuffer(): FakeSourceBuffer {
    return this.sb;
  }
}

class FakeVideo extends Events {
  style = { cssText: "" };
  muted = false;
  autoplay = false;
  playsInline = false;
  src = "";
  readyState = 4;
  videoWidth = 144;
  currentTime = 0;
  paused = true;
  frames = 0;
  setAttribute(): void {}
  removeAttribute(): void {}
  load(): void {}
  pause(): void {}
  remove(): void {}
  play(): Promise<void> {
    this.paused = false;
    return Promise.resolve();
  }
  getVideoPlaybackQuality() {
    return { totalVideoFrames: this.frames };
  }
}

const SPS = Buffer.from("6742c01eda09086c0440000003004000000f03c58ba8", "hex");
const CONFIG = new Uint8Array([0, 0, 0, 1, ...SPS, 0, 0, 0, 1, 0x68, 0xce, 0x3c, 0x80]);
const KEY = new Uint8Array([0, 0, 0, 1, 0x65, 1, 2, 3]);
const DELTA = new Uint8Array([0, 0, 0, 1, 0x41, 1, 2, 3]);

function rig() {
  const video = new FakeVideo();
  const frames: Array<() => void> = [];
  g.document = { createElement: () => video, body: { appendChild() {} } };
  g.MediaSource = FakeMediaSource;
  (URL as unknown as Record<string, unknown>).createObjectURL = () => "blob:fake";
  (URL as unknown as Record<string, unknown>).revokeObjectURL = () => {};
  g.requestAnimationFrame = (fn: () => void) => frames.push(fn);
  g.cancelAnimationFrame = () => {};
  let failures = 0;
  const canvas = { width: 144, height: 256, getContext: () => ({ drawImage() {} }) };
  const pb = new MsePlayback(
    { canvas: canvas as unknown as HTMLCanvasElement, onPicture() {}, onFailure: () => failures++ },
    CONFIG,
  );
  const ms = FakeMediaSource.last;
  ms.fire("sourceopen");
  ms.sb.finish(null); // the init segment is in
  /** The browser presents a new picture and the page copies it onto the canvas. */
  const paint = () => {
    video.frames++;
    frames.shift()?.();
  };
  return { pb, ms, sb: ms.sb, video, paint, failures: () => failures };
}

test("the buffer figure is unknown until the first picture is on the canvas", () => {
  const t = rig();
  t.pb.push(true, 0, KEY);
  t.sb.finish(0.033333);
  assert.equal(t.pb.bufferMs, null);
  t.paint();
  assert.equal(t.pb.bufferMs, 33);
  t.pb.close();
});

test("the buffer figure counts pictures still waiting to be appended, not only those already buffered", () => {
  const t = rig();
  t.pb.push(true, 0, KEY);
  t.sb.finish(0.033333); // picture 1 is buffered
  t.pb.push(false, 33_333, DELTA); // appended at once, still in flight
  t.pb.push(false, 66_666, DELTA); // the browser is busy: queued
  t.pb.push(false, 100_000, DELTA); // queued
  t.paint();
  assert.equal(t.sb.appended.length, 3, "init, picture 1, picture 2: the others wait");
  assert.equal(t.pb.bufferMs, 133, "33 ms buffered + 33 ms in flight + 67 ms queued");

  t.sb.finish(0.066666); // picture 2 lands; the two queued ones go out together
  assert.equal(t.sb.appended.length, 4);
  assert.equal(t.pb.bufferMs, 133, "the same pictures, now in flight instead of queued");

  t.sb.finish(0.133333);
  assert.equal(t.pb.bufferMs, 133, "and now all buffered");
  t.pb.close();
});

test("a playhead that has run past the buffered end reports no backlog, never a negative figure", () => {
  const t = rig();
  t.pb.push(true, 0, KEY);
  t.sb.finish(0.033333);
  t.paint();
  t.video.currentTime = 1.4;
  assert.equal(t.pb.bufferMs, 0);
  t.pb.close();
});
