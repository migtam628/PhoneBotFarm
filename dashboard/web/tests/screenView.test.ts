import test from "node:test";
import assert from "node:assert/strict";
import { neighbor, parseView, pickFocus, screenTarget } from "../src/screenView.ts";

test("only an explicit focus is remembered as focus; anything else is the wall", () => {
  assert.equal(parseView("focus"), "focus");
  assert.equal(parseView("wall"), "wall");
  assert.equal(parseView(null), "wall");
  assert.equal(parseView(""), "wall");
  assert.equal(parseView("FOCUS"), "wall");
  assert.equal(parseView("<script>"), "wall");
});

test("the Screen link goes to the wall, or to the phone last in focus when focus was the last view", () => {
  assert.equal(screenTarget("wall", "R58X0101AAA"), "/screen");
  assert.equal(screenTarget("focus", null), "/screen");
  assert.equal(screenTarget("focus", "R58X0101AAA"), "/screen/R58X0101AAA");
  assert.equal(screenTarget("focus", "a b/c"), "/screen/a%20b%2Fc");
});

test("switching to focus picks the phone last in focus if it is still ready, else the first ready phone", () => {
  assert.equal(pickFocus("B", ["A", "B", "C"]), "B");
  assert.equal(pickFocus("Z", ["A", "B"]), "A");
  assert.equal(pickFocus(null, ["A", "B"]), "A");
  assert.equal(pickFocus("A", []), null);
});

test("previous and next phone wrap around the ready phones", () => {
  const ready = ["A", "B", "C"];
  assert.equal(neighbor(ready, "A", 1), "B");
  assert.equal(neighbor(ready, "C", 1), "A");
  assert.equal(neighbor(ready, "A", -1), "C");
  assert.equal(neighbor(ready, "B", -1), "A");
});

test("from a phone that is not in the list, next is the first and previous the last; an empty list has none", () => {
  assert.equal(neighbor(["A", "B"], "Z", 1), "A");
  assert.equal(neighbor(["A", "B"], "Z", -1), "B");
  assert.equal(neighbor([], "A", 1), null);
  assert.equal(neighbor(["A"], "A", 1), "A");
});
