import test from "node:test";
import assert from "node:assert/strict";
import { describeFrames, describeVideo } from "../src/stream/player.ts";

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

test("frames are counted when there are some, and a screen that sends none says so instead of reading 0", () => {
  assert.equal(describeFrames(30), "30 frames a second");
  assert.equal(describeFrames(1), "1 frame a second");
  assert.equal(describeFrames(0), "no new frames");
});
