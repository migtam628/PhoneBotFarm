// The player against a fake browser: WebSocket, VideoDecoder and the timers are stand-ins, so what is checked
// is the player's own decisions when the decoder fails, which a real Chrome only does by accident.
import test from "node:test";
import assert from "node:assert/strict";
import { StreamPlayer } from "../src/stream/player.ts";

const g = globalThis as unknown as Record<string, unknown>;

class FakeChunk {
  init: { type: string; timestamp: number; data: Uint8Array };
  constructor(init: { type: string; timestamp: number; data: Uint8Array }) {
    this.init = init;
  }
}

class FakeDecoder {
  static all: FakeDecoder[] = [];
  init: { output(f: unknown): void; error(e: unknown): void };
  state = "unconfigured";
  decodeQueueSize = 0;
  decoded: FakeChunk[] = [];
  throwOnNextDecode = false;
  constructor(init: { output(f: unknown): void; error(e: unknown): void }) {
    this.init = init;
    FakeDecoder.all.push(this);
  }
  configure(): void {
    this.state = "configured";
  }
  decode(c: FakeChunk): void {
    if (this.throwOnNextDecode) {
      this.throwOnNextDecode = false;
      throw new Error("InvalidStateError");
    }
    this.decoded.push(c);
  }
  close(): void {
    this.state = "closed";
  }
  /** What a browser does when it cannot decode: close the decoder, then call the error callback. */
  fail(): void {
    this.state = "closed";
    this.init.error(new Error("EncodingError"));
  }
}

class FakeSocket {
  static all: FakeSocket[] = [];
  static OPEN = 1;
  url: string;
  readyState = 1;
  binaryType = "";
  closed = false;
  onopen: unknown = null;
  onmessage: ((m: { data: unknown }) => void) | null = null;
  onclose: ((e: { code: number }) => void) | null = null;
  onerror: unknown = null;
  constructor(url: string) {
    this.url = url;
    FakeSocket.all.push(this);
  }
  send(): void {}
  close(): void {
    this.closed = true;
    this.readyState = 3;
  }
}

const SPS = Buffer.from("6742c01eda09086c0440000003004000000f03c58ba8", "hex");
const CONFIG = [0, 0, 0, 1, ...SPS, 0, 0, 0, 1, 0x68, 0xce, 0x3c, 0x80];
const KEY = [0, 0, 0, 1, 0x65, 1, 2, 3];
const DELTA = [0, 0, 0, 1, 0x41, 1, 2, 3];

function frame(kind: 0 | 1 | 2, data: number[]): ArrayBuffer {
  const b = new ArrayBuffer(9 + data.length);
  const v = new DataView(b);
  v.setUint8(0, kind);
  v.setBigUint64(1, 0n);
  new Uint8Array(b, 9).set(data);
  return b;
}

function lab(onStats: (s: unknown) => void = () => {}) {
  FakeDecoder.all = [];
  FakeSocket.all = [];
  const timeouts: Array<() => void> = [];
  const frames: Array<() => void> = [];
  g.window = {
    isSecureContext: true,
    setInterval: () => 1,
    clearInterval: () => {},
    setTimeout: (fn: () => void) => timeouts.push(fn),
    clearTimeout: () => {},
  };
  g.VideoDecoder = FakeDecoder;
  g.EncodedVideoChunk = FakeChunk;
  g.WebSocket = FakeSocket;
  g.requestAnimationFrame = (fn: () => void) => frames.push(fn);
  g.cancelAnimationFrame = () => {};
  const states: string[] = [];
  const canvas = { width: 0, height: 0, getContext: () => ({ drawImage() {} }) };
  const player = new StreamPlayer({
    url: "wss://lab/api/stream/R58X0101AAA",
    canvas: canvas as unknown as HTMLCanvasElement,
    onState: (s) => states.push(s),
    onStats,
    onEvent() {},
  });
  player.start();
  const ws = FakeSocket.all[0];
  const send = (kind: 0 | 1 | 2, data: number[]) => ws.onmessage?.({ data: frame(kind, data) });
  /** The decoder hands over a picture and the browser paints it. */
  const paint = (d: FakeDecoder) => {
    d.init.output({ close() {} });
    frames.shift()?.();
  };
  const latest = () => FakeDecoder.all[FakeDecoder.all.length - 1];
  return { player, ws, send, paint, latest, states, timeouts };
}

test("a decoder error is recovered at the next key frame instead of freezing the picture", () => {
  const t = lab();
  t.send(0, CONFIG);
  t.send(1, KEY);
  assert.equal(FakeDecoder.all.length, 1);
  assert.equal(t.latest().decoded.length, 1);

  t.latest().fail();
  t.send(2, DELTA); // a delta cannot start a picture
  assert.equal(FakeDecoder.all.length, 1);

  t.send(1, KEY);
  assert.equal(FakeDecoder.all.length, 2, "a new decoder is built from the cached configuration");
  assert.equal(t.latest().decoded.length, 1, "and it decodes that key frame");
  t.send(2, DELTA);
  assert.equal(t.latest().decoded.length, 2, "deltas follow again");
  t.player.stop();
});

test("decode() throwing is recovered the same way", () => {
  const t = lab();
  t.send(0, CONFIG);
  t.latest().throwOnNextDecode = true;
  t.send(1, KEY);
  assert.equal(t.latest().decoded.length, 0);

  t.send(1, KEY);
  assert.equal(FakeDecoder.all.length, 2);
  assert.equal(t.latest().decoded.length, 1);
  t.player.stop();
});

test("a browser that never manages to decode ends as unsupported, so the screenshot view takes over", () => {
  const t = lab();
  t.send(0, CONFIG);
  t.send(1, KEY);
  t.latest().fail();
  t.send(1, KEY);
  t.latest().fail();
  t.send(1, KEY);
  t.latest().fail();

  assert.equal(t.states[t.states.length - 1], "unsupported");
  assert.equal(t.ws.closed, true, "the socket is let go");
  assert.equal(t.timeouts.length, 0, "and nothing reconnects");
});

test("a decoder that worked and then keeps failing reconnects for a fresh start", () => {
  const t = lab();
  t.send(0, CONFIG);
  t.send(1, KEY);
  t.paint(t.latest());
  for (let i = 0; i < 3; i++) {
    t.latest().fail();
    t.send(1, KEY);
  }
  assert.equal(t.ws.closed, true);
  assert.notEqual(t.states[t.states.length - 1], "unsupported");

  t.ws.onclose?.({ code: 1006 }); // what the browser does after close()
  assert.equal(t.states[t.states.length - 1], "waiting");
  assert.equal(t.timeouts.length, 1);
  t.timeouts[0]();
  assert.equal(FakeSocket.all.length, 2, "a second connection is made");
  t.player.stop();
});

test("a picture on the screen clears the failure count", () => {
  const t = lab();
  t.send(0, CONFIG);
  t.send(1, KEY);
  t.latest().fail();
  t.send(1, KEY);
  t.latest().fail();
  t.send(1, KEY);
  t.paint(t.latest());
  t.latest().fail();
  t.send(1, KEY);
  t.latest().fail();
  t.send(1, KEY);

  assert.equal(t.ws.closed, false);
  assert.notEqual(t.states[t.states.length - 1], "unsupported");
  assert.equal(FakeDecoder.all.length, 5, "every failure was followed by a rebuilt decoder");
  assert.equal(t.latest().decoded.length, 1, "still recovering in place");
  t.player.stop();
});

test("the once-a-second stats say which engine is playing, and the fast engine has no buffer figure", () => {
  const got: Array<{ fps: number; engine: string; bufferMs: number | null }> = [];
  const t = lab((s) => got.push(s as (typeof got)[number]));
  t.send(0, CONFIG);
  t.send(1, KEY);
  t.paint(t.latest());
  (t.player as unknown as { report(): void }).report();
  assert.equal(got.length, 1);
  assert.equal(got[0].fps, 1);
  assert.equal(got[0].engine, "webcodecs");
  assert.equal(got[0].bufferMs, null);
  t.player.stop();
});

test("the stats count the pictures dropped when the decoder falls behind; a quiet phone drops none", () => {
  const got: Array<{ fps: number; dropped: number }> = [];
  const t = lab((s) => got.push(s as (typeof got)[number]));
  const report = () => (t.player as unknown as { report(): void }).report();
  t.send(0, CONFIG);
  t.send(1, KEY);
  t.paint(t.latest());
  report();
  assert.deepEqual([got[0].fps, got[0].dropped], [1, 0], "one picture in a second is a quiet phone, not an overloaded browser");

  t.latest().decodeQueueSize = 9; // the decoder is backed up
  t.send(2, DELTA); // this one trips the drop
  t.send(2, DELTA); // and these are skipped until the next key frame
  t.send(2, DELTA);
  report();
  assert.equal(got[1].dropped, 3);

  t.latest().decodeQueueSize = 0;
  t.send(1, KEY); // caught up again
  t.send(2, DELTA);
  report();
  assert.equal(got[2].dropped, 0);
  t.player.stop();
});

test("deltas skipped while waiting for the first key frame are not drops", () => {
  const got: Array<{ dropped: number }> = [];
  const t = lab((s) => got.push(s as (typeof got)[number]));
  t.send(0, CONFIG);
  t.send(2, DELTA); // a stream that starts mid-GOP: nothing is wrong with the browser
  t.send(2, DELTA);
  (t.player as unknown as { report(): void }).report();
  assert.equal(got[0].dropped, 0);
  t.player.stop();
});
