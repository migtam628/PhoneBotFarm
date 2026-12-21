import { test } from "node:test";
import assert from "node:assert/strict";
import {
  gestureMsg,
  keyMsg,
  parseEvent,
  parseFrame,
  pasteMsg,
  pingMsg,
  scrollMsg,
  syncMsg,
  textMsg,
  touchMsg,
  wakeMsg,
} from "../src/stream/protocol.ts";

function frame(kind: number, pts: bigint, data: number[]): ArrayBuffer {
  const b = new ArrayBuffer(9 + data.length);
  const v = new DataView(b);
  v.setUint8(0, kind);
  v.setBigUint64(1, pts);
  new Uint8Array(b, 9).set(data);
  return b;
}

test("parseFrame reads a session packet", () => {
  const b = new ArrayBuffer(9);
  const v = new DataView(b);
  v.setUint8(0, 3);
  v.setUint32(1, 144);
  v.setUint32(5, 256);
  assert.deepEqual(parseFrame(b), { kind: "session", width: 144, height: 256 });
});

test("parseFrame reads config, key and delta frames with their timestamps", () => {
  const cfg = parseFrame(frame(0, 0n, [0, 0, 0, 1, 0x67]));
  assert.ok(cfg.kind === "config");
  assert.equal(cfg.ptsUs, 0);
  assert.deepEqual(Array.from(cfg.data), [0, 0, 0, 1, 0x67]);

  const key = parseFrame(frame(1, 1_500_000n, [9, 9]));
  assert.ok(key.kind === "key");
  assert.equal(key.ptsUs, 1_500_000);
  assert.deepEqual(Array.from(key.data), [9, 9]);

  const delta = parseFrame(frame(2, 4_000_000_000_000n, [7]));
  assert.ok(delta.kind === "delta");
  assert.equal(delta.ptsUs, 4_000_000_000_000); // an hour and more: still exact
  assert.deepEqual(Array.from(delta.data), [7]);
});

test("parseFrame refuses what is not a frame", () => {
  assert.throws(() => parseFrame(new ArrayBuffer(0)));
  assert.throws(() => parseFrame(new ArrayBuffer(4)));
  assert.throws(() => parseFrame(frame(9, 0n, [1])));
  const short = new ArrayBuffer(5);
  new DataView(short).setUint8(0, 3);
  assert.throws(() => parseFrame(short));
});

test("parseEvent reads every event the server sends", () => {
  assert.deepEqual(parseEvent('{"t":"hello","name":"fake-R58","profile":"focus"}'), {
    t: "hello",
    name: "fake-R58",
    profile: "focus",
  });
  assert.deepEqual(parseEvent('{"t":"status","state":"waiting"}'), { t: "status", state: "waiting" });
  assert.deepEqual(parseEvent('{"t":"closed","reason":"warm","detail":"Too hot."}'), {
    t: "closed",
    reason: "warm",
    detail: "Too hot.",
  });
  assert.deepEqual(parseEvent('{"t":"pong","n":7}'), { t: "pong", n: 7 });
  assert.deepEqual(
    parseEvent('{"t":"sync","active":["A","B"],"skipped":[{"serial":"C","reason":"warm"}]}'),
    { t: "sync", active: ["A", "B"], skipped: [{ serial: "C", reason: "warm" }] },
  );
});

test("parseEvent returns null for what it does not know or what is malformed", () => {
  for (const text of [
    "not json",
    "null",
    "[]",
    '{"t":"future-thing"}',
    '{"t":"pong"}',
    '{"t":"closed","reason":5}',
    '{"t":"sync","active":"A","skipped":[]}',
    '{"t":"sync","active":[],"skipped":[{"serial":1}]}',
  ]) {
    assert.equal(parseEvent(text), null, text);
  }
});

test("the messages are the JSON the server reads", () => {
  assert.deepEqual(JSON.parse(touchMsg("down", 3, 0.25, 0.75)), { t: "touch", a: "down", id: 3, x: 0.25, y: 0.75 });
  assert.deepEqual(JSON.parse(scrollMsg(0.5, 0.5, 0, -1)), { t: "scroll", x: 0.5, y: 0.5, dx: 0, dy: -1 });
  assert.deepEqual(JSON.parse(keyMsg("up", 66)), { t: "key", a: "up", code: 66 });
  assert.deepEqual(JSON.parse(textMsg("héllo")), { t: "text", s: "héllo" });
  assert.deepEqual(JSON.parse(pasteMsg("a\nb")), { t: "paste", s: "a\nb" });
  assert.deepEqual(JSON.parse(pingMsg(12)), { t: "ping", n: 12 });
  assert.deepEqual(JSON.parse(wakeMsg()), { t: "wake" });
  assert.equal(syncMsg(["a", "b"]), '{"t":"sync","serials":["a","b"]}');
  assert.equal(syncMsg([]), '{"t":"sync","serials":[]}');
});

test("positions are trimmed to four decimals, which is finer than any screen", () => {
  assert.deepEqual(JSON.parse(touchMsg("move", 0, 1 / 3, 2 / 3)), { t: "touch", a: "move", id: 0, x: 0.3333, y: 0.6667 });
});

test("a gesture is one small message naming it", () => {
  assert.deepEqual(JSON.parse(gestureMsg("swipe-up")), { t: "gesture", g: "swipe-up" });
});
