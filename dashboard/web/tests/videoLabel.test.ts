import test from "node:test";
import assert from "node:assert/strict";
import { describeVideo } from "../src/stream/player.ts";

test("the fast engine is named plainly and shows no buffer figure", () => {
  assert.equal(describeVideo("webcodecs", null), "fast video");
});

test("the compatibility engine says so and how much it holds back", () => {
  assert.equal(describeVideo("mse", 126), "compatibility video, 126 ms buffered");
  assert.equal(describeVideo("mse", 0), "compatibility video, 0 ms buffered");
});

test("the compatibility engine before its first picture has no figure yet", () => {
  assert.equal(describeVideo("mse", null), "compatibility video");
});
