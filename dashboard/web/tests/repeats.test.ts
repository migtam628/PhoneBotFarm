import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { DEFAULT_EVERY, MAX_EVERY, MIN_EVERY, everyProblem, parseEvery, repeatStatus, repeatTitle, repeatTargets, repeatWho, type Repeat } from "../src/repeats.ts";

const base: Repeat = {
  id: "ab12cd34",
  gesture: "swipe-up",
  label: "Swipe up",
  serials: ["A", "B", "C", "D"],
  every: 30,
  runs: 0,
  running: false,
  last: null,
  next_in: 0,
};

test("a repeat starts at 30 seconds, and the limits are the server's", () => {
  assert.equal(DEFAULT_EVERY, 30);
  const py = readFileSync(new URL("../../server/app/services/repeats.py", import.meta.url), "utf8");
  assert.equal(Number(/^MIN_EVERY = ([\d.]+)/m.exec(py)?.[1]), MIN_EVERY);
  assert.equal(Number(/^MAX_EVERY = ([\d.]+)/m.exec(py)?.[1]), MAX_EVERY);
});

test("the gap is read from what is typed", () => {
  assert.equal(parseEvery("30"), 30);
  assert.equal(parseEvery(" 45 "), 45);
  assert.equal(parseEvery("7.5"), 7.5);
  assert.equal(parseEvery(String(MIN_EVERY)), MIN_EVERY);
  assert.equal(parseEvery(String(MAX_EVERY)), MAX_EVERY);
  for (const bad of ["", "   ", "abc", "4", "0", "-30", "3601", "1e9", "NaN", "Infinity", "30 seconds"]) assert.equal(parseEvery(bad), null, bad);
});

test("a gap that is not allowed says what is", () => {
  assert.equal(everyProblem("30"), "");
  assert.equal(everyProblem("4"), "Pick between 5 and 3600 seconds.");
  assert.equal(everyProblem(""), "Pick between 5 and 3600 seconds.");
  assert.equal(everyProblem("abc"), "Pick between 5 and 3600 seconds.");
});

test("a repeat is named by its gesture, its gap and its phones", () => {
  assert.equal(repeatTitle(base), "Swipe up every 30 seconds on 4 phones");
  assert.equal(repeatTitle({ ...base, serials: ["A"], every: 60, label: "Tap" }), "Tap every 60 seconds on 1 phone");
  assert.equal(repeatTitle({ ...base, every: 7.5 }), "Swipe up every 7.5 seconds on 4 phones");
});

test("the status says what it is doing now and what it did last", () => {
  assert.equal(repeatStatus(base), "Starting now.");
  assert.equal(repeatStatus({ ...base, running: true, runs: 3 }), "Playing now.");
  const done = { at: 1, ok: 4, total: 4, problem: null, message: "Swipe up: done on 4 of 4 phones." };
  assert.equal(repeatStatus({ ...base, runs: 1, last: done, next_in: 12.2 }), "Ran 1 time. Swipe up: done on 4 of 4 phones. Next in 13 seconds.");
  assert.equal(repeatStatus({ ...base, runs: 5, last: done, next_in: 1 }), "Ran 5 times. Swipe up: done on 4 of 4 phones. Next in 1 second.");
  assert.equal(repeatStatus({ ...base, runs: 5, last: done, next_in: 0 }), "Ran 5 times. Swipe up: done on 4 of 4 phones. Next any moment.");
  const left = { at: 1, ok: 3, total: 4, problem: "The phone is too warm.", message: "Swipe up: done on 3 of 4 phones." };
  assert.equal(repeatStatus({ ...base, runs: 2, last: left, next_in: 20 }), "Ran 2 times. Swipe up: done on 3 of 4 phones. The phone is too warm. Next in 20 seconds.");
});

test("a repeat from the main phone goes to it, and to the ticked phones only while they follow", () => {
  assert.deepEqual(repeatTargets("M", ["A", "B"], true), ["M", "A", "B"]);
  assert.deepEqual(repeatTargets("M", ["A", "B"], false), ["M"]);
  assert.deepEqual(repeatTargets("M", [], true), ["M"]);
  assert.deepEqual(repeatTargets("M", ["M", "A"], true), ["M", "A"]);
});

test("the line under Start says who the repeat will play on", () => {
  assert.equal(repeatWho(4, false), "Repeats on 4 ticked phones.");
  assert.equal(repeatWho(1, false), "Repeats on 1 ticked phone.");
  assert.equal(repeatWho(1, true), "Repeats on this phone.");
  assert.equal(repeatWho(3, true), "Repeats on this phone and 2 ticked phones.");
  assert.equal(repeatWho(2, true), "Repeats on this phone and 1 ticked phone.");
});
