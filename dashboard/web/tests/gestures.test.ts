import { test } from "node:test";
import assert from "node:assert/strict";
import { GESTURES, gestureTarget } from "../src/gestures.ts";

test("every gesture has a key, a label and a hint, and no key repeats", () => {
  const keys = GESTURES.map((g) => g.key);
  assert.equal(new Set(keys).size, keys.length);
  for (const g of GESTURES) {
    assert.match(g.key, /^[a-z]+(-[a-z]+)?$/);
    assert.ok(g.label.length > 0 && g.hint.length > 0);
  }
});

test("the page offers the four swipes first, then the rest", () => {
  assert.deepEqual(
    GESTURES.map((g) => g.key),
    ["swipe-up", "swipe-down", "swipe-left", "swipe-right", "tap", "double-tap", "long-press", "pinch-in", "pinch-out"],
  );
});

test("the line under the buttons says who a gesture goes to", () => {
  assert.equal(gestureTarget(0), "No phones are ticked.");
  assert.equal(gestureTarget(1), "Sends to 1 ticked phone.");
  assert.equal(gestureTarget(7), "Sends to 7 ticked phones.");
});

test("on the main phone, the line says whether the ticked phones follow", () => {
  assert.equal(gestureTarget(3, { main: true, sync: true }), "Sends to this phone and 3 ticked phones.");
  assert.equal(gestureTarget(1, { main: true, sync: true }), "Sends to this phone and 1 ticked phone.");
  assert.equal(gestureTarget(3, { main: true, sync: false }), "Sends to this phone. Turn on the switch above to send to the ticked ones too.");
  assert.equal(gestureTarget(0, { main: true, sync: true }), "Sends to this phone. No other phones are ticked.");
});
