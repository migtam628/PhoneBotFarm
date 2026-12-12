import test from "node:test";
import assert from "node:assert/strict";
import { fitGrid } from "../src/gridFit.ts";

test("100 phones on a 1920 x 1080 screen make 20 columns and 5 rows of tall tiles", () => {
  const g = fitGrid(100, 1920, 1080);
  assert.equal(g.cols, 20);
  assert.equal(g.rows, 5);
  assert.ok(g.tileWidth >= 86 && g.tileWidth <= 96, `tile is ${g.tileWidth} wide`);
  assert.ok(Math.abs(g.tileHeight - g.tileWidth * (19.5 / 9)) < 2, "tiles keep the phone's shape");
  assert.equal(g.scroll, false);
  // The whole grid fits the screen, gaps included.
  assert.ok(g.cols * g.tileWidth + (g.cols - 1) * 8 <= 1920);
  assert.ok(g.rows * g.tileHeight + (g.rows - 1) * 8 <= 1080);
});

test("one phone is as big as the height allows", () => {
  const g = fitGrid(1, 1920, 1080);
  assert.deepEqual([g.cols, g.rows], [1, 1]);
  assert.ok(g.tileHeight <= 1080 && g.tileHeight >= 1070, `tile is ${g.tileHeight} tall`);
  assert.equal(g.scroll, false);
});

test("no phones, or a window that has not been measured yet, draw nothing", () => {
  assert.deepEqual(fitGrid(0, 1920, 1080), { cols: 0, rows: 0, tileWidth: 0, tileHeight: 0, scroll: false });
  assert.deepEqual(fitGrid(10, 0, 0), { cols: 0, rows: 0, tileWidth: 0, tileHeight: 0, scroll: false });
});

test("a tall narrow window picks fewer columns than a wide one", () => {
  const wide = fitGrid(10, 1920, 1080);
  const tall = fitGrid(10, 400, 1400);
  assert.equal(wide.cols, 5);
  assert.ok(tall.cols < wide.cols, `${tall.cols} columns when tall, ${wide.cols} when wide`);
  assert.ok(tall.cols * tall.tileWidth + (tall.cols - 1) * 8 <= 400);
});

test("when the best tile would be narrower than the minimum, tiles stay that wide and the grid scrolls", () => {
  const g = fitGrid(1000, 800, 600);
  assert.equal(g.scroll, true);
  assert.equal(g.tileWidth, 72);
  assert.equal(g.cols, 10);
  assert.equal(g.rows, 100);
  assert.ok(g.cols * g.tileWidth + (g.cols - 1) * 8 <= 800);
});

test("the options change the gap, the shape and the minimum", () => {
  const a = fitGrid(100, 1920, 1080, { gap: 0 });
  const b = fitGrid(100, 1920, 1080, { gap: 24 });
  assert.ok(a.tileWidth > b.tileWidth);
  const square = fitGrid(1, 1000, 500, { aspect: 1 });
  assert.equal(square.tileWidth, 500);
  const big = fitGrid(100, 1920, 1080, { minTile: 120 });
  assert.equal(big.scroll, true);
  assert.equal(big.tileWidth, 120);
});
