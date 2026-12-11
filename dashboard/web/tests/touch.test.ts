import { test } from "node:test";
import assert from "node:assert/strict";
import { PointerSlots, pictureFraction } from "../src/stream/touch.ts";

test("PointerSlots hands out 0 to 9, then nothing", () => {
  const s = new PointerSlots();
  const got = Array.from({ length: 10 }, (_, i) => s.slot(100 + i));
  assert.deepEqual(got, [0, 1, 2, 3, 4, 5, 6, 7, 8, 9]);
  assert.equal(s.slot(200), null);
});

test("the same pointer keeps its slot, and a released slot is reused", () => {
  const s = new PointerSlots();
  assert.equal(s.slot(7), 0);
  assert.equal(s.slot(8), 1);
  assert.equal(s.slot(7), 0);
  s.release(7);
  assert.equal(s.slot(9), 0);
  assert.equal(s.slot(8), 1);
  s.release(12345); // a pointer that was never down is fine
});

const canvas = { left: 100, top: 50, width: 360, height: 780 };

test("pictureFraction is the centre for the middle of a letterboxed canvas", () => {
  // a landscape picture in a tall box: black bars above and below
  const f = pictureFraction(280, 440, canvas, 2340, 1080);
  assert.ok(f && Math.abs(f.x - 0.5) < 1e-9 && Math.abs(f.y - 0.5) < 1e-9, JSON.stringify(f));
});

test("pictureFraction is null in the bars", () => {
  assert.equal(pictureFraction(280, 60, canvas, 2340, 1080), null);
  assert.equal(pictureFraction(280, 820, canvas, 2340, 1080), null);
  assert.equal(pictureFraction(50, 440, canvas, 1080, 2640), null); // left of a tall picture
});

test("the same click lands differently when the phone turns", () => {
  const upright = pictureFraction(280, 400, canvas, 1080, 2340); // fills the box
  const turned = pictureFraction(280, 400, canvas, 2340, 1080); // a strip across the middle
  assert.ok(upright && Math.abs(upright.y - (400 - 50) / 780) < 1e-9);
  assert.ok(turned && Math.abs(turned.y - 0.2593) < 0.001, JSON.stringify(turned));
  assert.equal(pictureFraction(280, 100, canvas, 2340, 1080), null); // the same top-of-screen click is now a bar
});

test("pictureFraction does not divide by a picture that has no size yet", () => {
  assert.equal(pictureFraction(280, 440, canvas, 0, 0), null);
});
