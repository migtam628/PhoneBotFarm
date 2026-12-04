// Run with: node --test --experimental-strip-types tests/   (Node 22.6+)
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  clamp01,
  containedRect,
  onPicture,
  toFraction,
} from "../src/screenMath.ts";

const box = { left: 100, top: 50, width: 360, height: 780 }; // a 9:19.5 frame

test("a portrait screenshot that matches the frame fills it", () => {
  assert.deepEqual(containedRect(box, 1080, 2340), box);
});

test("a landscape screenshot is letterboxed top and bottom", () => {
  const pic = containedRect(box, 2340, 1080);
  assert.equal(pic.width, 360);
  assert.ok(Math.abs(pic.height - 166.15) < 0.01);
  assert.ok(Math.abs(pic.top - (50 + (780 - pic.height) / 2)) < 1e-9);
  // The centre of the frame is the centre of the picture.
  const mid = toFraction(pic, 280, 440);
  assert.ok(
    Math.abs(mid.x - 0.5) < 1e-9 && Math.abs(mid.y - 0.5) < 1e-9,
    JSON.stringify(mid),
  );
  // The top-left corner of the picture is (0, 0), not a point inside the black bar.
  const f = toFraction(pic, pic.left, pic.top);
  assert.ok(Math.abs(f.x) < 1e-9 && Math.abs(f.y) < 1e-9);
  // A click in the black bar above the picture is off the picture.
  assert.equal(onPicture(toFraction(pic, 280, 60)), false);
});

test("a taller screenshot is letterboxed left and right", () => {
  const pic = containedRect(box, 1080, 2640);
  assert.equal(pic.height, 780);
  assert.ok(pic.left > 100 && pic.width < 360);
  assert.equal(onPicture(toFraction(pic, 101, 400)), false);
});

test("clamp01 keeps a swipe end on the picture", () => {
  assert.deepEqual(clamp01({ x: -0.2, y: 1.4 }), { x: 0, y: 1 });
});
