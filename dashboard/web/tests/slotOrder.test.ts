import test from "node:test";
import assert from "node:assert/strict";
import { othersIn, reconcileSlots } from "../src/slotOrder.ts";

const L = ["A", "B", "C", "D"];

test("the first order is the list's own, with the open phone left out of the others", () => {
  const s = reconcileSlots(null, L, "A");
  assert.deepEqual(s.order, L);
  assert.deepEqual(othersIn(s, ["A", "B", "C", "D"]), ["B", "C", "D"]);
});

test("opening a phone from the wall gives its slot to the phone that was open", () => {
  const first = reconcileSlots(null, L, "A");
  const next = reconcileSlots(first, L, "C");
  assert.deepEqual(othersIn(next, L), ["B", "A", "D"]);
  assert.equal(next.current, "C");
});

test("going back puts everything where it was", () => {
  const a = reconcileSlots(null, L, "A");
  const c = reconcileSlots(a, L, "C");
  assert.deepEqual(othersIn(reconcileSlots(c, L, "A"), L), ["B", "C", "D"]);
});

test("a phone that appears is added at the end, and one that is gone leaves its slot", () => {
  const s = reconcileSlots(null, L, "A");
  assert.deepEqual(othersIn(reconcileSlots(s, ["A", "B", "C", "D", "E"], "A"), ["A", "B", "C", "D", "E"]), ["B", "C", "D", "E"]);
  assert.deepEqual(othersIn(reconcileSlots(s, ["A", "B", "D"], "A"), ["A", "B", "D"]), ["B", "D"]);
});

test("when the phone that was open is gone, the new one keeps the slot it had", () => {
  const s = reconcileSlots(null, L, "A");
  const next = reconcileSlots(s, ["B", "C", "D"], "C");
  assert.deepEqual(othersIn(next, ["B", "C", "D"]), ["B", "D"]);
});

test("nothing to change gives back the very same state, so a page can settle", () => {
  const s = reconcileSlots(null, L, "B");
  assert.equal(reconcileSlots(s, L, "B"), s);
});

test("a phone outside the list can be open without moving anyone", () => {
  const s = reconcileSlots(null, L, "A");
  const next = reconcileSlots(s, L, "Z");
  assert.deepEqual(othersIn(next, L), ["A", "B", "C", "D"]);
});

test("the others are the phones in the list that are not open, in slot order", () => {
  const s = { order: ["D", "A", "B", "C"], current: "B" };
  assert.deepEqual(othersIn(s, ["A", "B", "C", "D"]), ["D", "A", "C"]);
  assert.deepEqual(othersIn(s, ["A", "C"]), ["A", "C"]);
});
