import test from "node:test";
import assert from "node:assert/strict";
import { tickAllOf, tickNoneOf } from "../src/syncTicks.ts";

test("Tick all brings back every listed phone and leaves other choices alone", () => {
  const left = new Set(["B", "C", "Z"]);
  assert.deepEqual([...tickAllOf(left, ["B", "C", "D"])].sort(), ["Z"]);
  assert.deepEqual([...left].sort(), ["B", "C", "Z"], "the set it was given is not changed");
});

test("Tick none leaves out every listed phone and keeps the ones already left out", () => {
  const left = new Set(["Z"]);
  assert.deepEqual([...tickNoneOf(left, ["B", "C"])].sort(), ["B", "C", "Z"]);
  assert.deepEqual([...left], ["Z"]);
});

test("Tick all then Tick none, and back, end where they say", () => {
  const others = ["B", "C", "D"];
  assert.equal(tickNoneOf(tickAllOf(new Set(), others), others).size, 3);
  assert.equal(tickAllOf(tickNoneOf(new Set(), others), others).size, 0);
});
