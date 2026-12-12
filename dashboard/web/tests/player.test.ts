import test from "node:test";
import assert from "node:assert/strict";
import { asSentence, backoffMs, closedText, MAX_START_FAILS, shouldGiveUp, shouldReconnect, streamSupport } from "../src/stream/player.ts";

test("test_unsupported_when_insecure: plain http cannot decode, and the message points to pf-view", () => {
  const r = streamSupport({ isSecureContext: false, hasVideoDecoder: false });
  assert.equal(r.ok, false);
  assert.match(r.message, /pf-view/);
  assert.match(r.message, /https/i);
});

test("a secure page whose browser has no VideoDecoder is also unsupported, with the browser named as the cause", () => {
  const r = streamSupport({ isSecureContext: true, hasVideoDecoder: false });
  assert.equal(r.ok, false);
  assert.match(r.message, /pf-view/);
  assert.match(r.message, /browser/i);
});

test("a secure page with a VideoDecoder is supported", () => {
  const r = streamSupport({ isSecureContext: true, hasVideoDecoder: true });
  assert.equal(r.ok, true);
});

test("a plain-http page still gets live video through Media Source Extensions", () => {
  const r = streamSupport({ isSecureContext: false, hasVideoDecoder: false, hasMediaSource: true });
  assert.equal(r.ok, true);
  assert.equal(r.engine, "mse");
  assert.equal(r.message, "");
});

test("a secure page with a VideoDecoder uses WebCodecs even where Media Source Extensions exist", () => {
  const r = streamSupport({ isSecureContext: true, hasVideoDecoder: true, hasMediaSource: true });
  assert.equal(r.ok, true);
  assert.equal(r.engine, "webcodecs");
});

test("a secure page without a VideoDecoder falls back to Media Source Extensions", () => {
  const r = streamSupport({ isSecureContext: true, hasVideoDecoder: false, hasMediaSource: true });
  assert.equal(r.engine, "mse");
});

test("with neither engine there is no live video and no engine", () => {
  const r = streamSupport({ isSecureContext: false, hasVideoDecoder: false, hasMediaSource: false });
  assert.equal(r.ok, false);
  assert.equal(r.engine, null);
});

test("sign-in, origin and unknown-phone closes never reconnect", () => {
  for (const code of [4401, 4403, 4404]) assert.equal(shouldReconnect(code, ""), false, String(code));
});

test("a warm phone, a missing jar and a version mismatch never reconnect, whatever the close code", () => {
  for (const reason of ["warm", "jar-missing", "version"]) {
    assert.equal(shouldReconnect(1000, reason), false, reason);
    assert.equal(shouldReconnect(4429, reason), false, reason);
  }
});

test("a dropped link, a full wall, a lost phone and a restarting server all reconnect", () => {
  assert.equal(shouldReconnect(1006, ""), true);
  assert.equal(shouldReconnect(4429, "limit"), true);
  assert.equal(shouldReconnect(1000, "device-lost"), true);
  assert.equal(shouldReconnect(1000, "offline"), true);
  assert.equal(shouldReconnect(1000, "shutdown"), true);
  assert.equal(shouldReconnect(1000, "start-failed"), true);
});

test("backoff starts at half a second, doubles, and stops at five seconds", () => {
  assert.deepEqual([0, 1, 2, 3, 4, 5, 9].map(backoffMs), [500, 1000, 2000, 4000, 5000, 5000, 5000]);
});

test("closedText says what to do for each reason that stops the stream, and uses the server's words otherwise", () => {
  assert.match(closedText(4401, "", ""), /sign in/i);
  assert.match(closedText(4403, "", ""), /reload/i);
  assert.match(closedText(4404, "", ""), /isn't available|not available/i);
  assert.match(closedText(1000, "warm", "PF-03 is at 41.0 °C"), /warm/i);
  assert.match(closedText(1000, "jar-missing", ""), /installer/i);
  assert.match(closedText(1000, "version", ""), /reload|installer/i);
  assert.equal(closedText(1000, "start-failed", "The phone didn't answer in time."), "The phone didn't answer in time.");
  assert.ok(closedText(1006, "", "").length > 0);
});

test("a phone whose server will not start is given up on after a few tries, so the page can show why", () => {
  assert.equal(MAX_START_FAILS, 3);
  assert.equal(shouldGiveUp("start-failed", 2), false);
  assert.equal(shouldGiveUp("start-failed", 3), true);
  assert.equal(shouldGiveUp("start-failed", 4), true);
});

test("a phone that has already shown a picture keeps being retried, since it may just be restarting", () => {
  assert.equal(shouldGiveUp("start-failed", 50, true), false);
});

test("only failures to start count: a dropped link, a lost phone or a full wall keep trying", () => {
  for (const reason of ["", "device-lost", "offline", "limit", "shutdown"]) assert.equal(shouldGiveUp(reason, 99), false, reason);
});

test("a reason is shown as a sentence, whatever the server ended it with", () => {
  assert.equal(asSentence("It stopped"), "It stopped.");
  assert.equal(asSentence("It stopped."), "It stopped.");
  assert.equal(asSentence("Fatal signal 6 (SIGABRT)  "), "Fatal signal 6 (SIGABRT).");
  assert.equal(asSentence("Really?"), "Really?");
  assert.equal(asSentence(""), "");
});
