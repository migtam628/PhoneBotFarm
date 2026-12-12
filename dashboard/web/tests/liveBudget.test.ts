// Run with: node --test --experimental-strip-types tests/   (Node 22.6+)
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  BUDGET_MIN,
  BUDGET_START,
  GROW_BY,
  GROW_AFTER_MS,
  SHRINK_AFTER_MS,
  chooseLive,
  isBehind,
  parseBudgetSetting,
  snapshotEverySeconds,
  startBudget,
  stepBudget,
  type TileWant,
} from "../src/liveBudget.ts";

const tile = (serial: string, over: Partial<TileWant> = {}): TileWant => ({
  serial,
  visible: true,
  pinned: false,
  ticked: false,
  wasLive: false,
  lastUsed: 0,
  ...over,
});

test("the budget starts at 24 whatever the tile count (the list of phones may not have loaded yet)", () => {
  assert.equal(BUDGET_START, 24);
  assert.equal(startBudget().budget, 24);
});

test("a short bad spell changes nothing", () => {
  let s = startBudget();
  s = stepBudget(s, { live: 24, slow: 20 }, 100, 1000);
  s = stepBudget(s, { live: 24, slow: 20 }, 100, 1000 + SHRINK_AFTER_MS - 1);
  assert.equal(s.budget, 24);
});

test("most live tiles running slow for 15 seconds takes a quarter off, never below the minimum", () => {
  let s = startBudget();
  s = stepBudget(s, { live: 24, slow: 20 }, 100, 0);
  s = stepBudget(s, { live: 24, slow: 20 }, 100, SHRINK_AFTER_MS);
  assert.equal(s.budget, 18); // 24 - 6
  // The clock restarts after a step, so the next drop needs another 15 seconds.
  s = stepBudget(s, { live: 18, slow: 15 }, 100, SHRINK_AFTER_MS + 1000);
  assert.equal(s.budget, 18);
  s = stepBudget(s, { live: 18, slow: 15 }, 100, SHRINK_AFTER_MS * 2 + 1000);
  assert.equal(s.budget, 14); // 18 - 4 (a quarter, rounded down, at least 1)
  let low = { budget: BUDGET_MIN, badSince: 0, goodSince: null };
  low = stepBudget(low, { live: 6, slow: 6 }, 100, SHRINK_AFTER_MS * 5);
  assert.equal(low.budget, BUDGET_MIN);
});

test("staying healthy for 30 seconds adds 4, up to the number of tiles", () => {
  let s = startBudget();
  s = stepBudget(s, { live: 24, slow: 0 }, 100, 0);
  s = stepBudget(s, { live: 24, slow: 0 }, 100, GROW_AFTER_MS - 1);
  assert.equal(s.budget, 24);
  s = stepBudget(s, { live: 24, slow: 0 }, 100, GROW_AFTER_MS);
  assert.equal(s.budget, 24 + GROW_BY);
  let small = startBudget();
  small = stepBudget(small, { live: 24, slow: 0 }, 26, 0);
  small = stepBudget(small, { live: 24, slow: 0 }, 26, GROW_AFTER_MS);
  assert.equal(small.budget, 26);
});

test("growing waits until the live tiles are actually using the budget", () => {
  // Only 10 of 24 allowed tiles are live (the rest are off screen): there is nothing to gain by growing.
  let s = startBudget();
  s = stepBudget(s, { live: 10, slow: 0 }, 100, 0);
  s = stepBudget(s, { live: 10, slow: 0 }, 100, GROW_AFTER_MS * 3);
  assert.equal(s.budget, 24);
});

test("the budget keeps what it learned when phones briefly go away", () => {
  const s = stepBudget({ budget: 40, badSince: null, goodSince: null }, { live: 8, slow: 0 }, 8, 0);
  assert.equal(s.budget, 40);
});

test("only visible tiles can be live", () => {
  const live = chooseLive([tile("a"), tile("b", { visible: false }), tile("c")], 10);
  assert.deepEqual([...live].sort(), ["a", "c"]);
});

test("never more than the budget", () => {
  const tiles = Array.from({ length: 50 }, (_, i) => tile(`p${i}`));
  assert.equal(chooseLive(tiles, 24).size, 24);
  assert.equal(chooseLive(tiles, 0).size, 0);
});

test("pinned first (most recently used first), then ticked, then the rest in order", () => {
  const tiles = [
    tile("a"),
    tile("b"),
    tile("c", { ticked: true }),
    tile("d", { pinned: true, lastUsed: 5 }),
    tile("e", { pinned: true, lastUsed: 9 }),
  ];
  assert.deepEqual([...chooseLive(tiles, 2)].sort(), ["d", "e"]);
  assert.deepEqual([...chooseLive(tiles, 3)].sort(), ["c", "d", "e"]);
  assert.deepEqual([...chooseLive(tiles, 4)].sort(), ["a", "c", "d", "e"]);
});

test("a tile that is live stays live over an equal one that is not", () => {
  const tiles = [tile("a"), tile("b"), tile("c", { wasLive: true })];
  assert.deepEqual([...chooseLive(tiles, 1)], ["c"]);
});

test("a pinned tile that is off screen is not made live", () => {
  assert.equal(chooseLive([tile("a", { visible: false, pinned: true })], 5).size, 0);
});

test("snapshots refresh every 30 seconds, and slower for a big wall so the host's queue keeps up", () => {
  assert.equal(snapshotEverySeconds(0), 30);
  assert.equal(snapshotEverySeconds(10), 30);
  assert.equal(snapshotEverySeconds(60), 30);
  assert.equal(snapshotEverySeconds(100), 50);
  assert.equal(snapshotEverySeconds(400), 200);
});

test("the stored setting is a number from 1 to 500, or Auto", () => {
  assert.equal(parseBudgetSetting(null), null);
  assert.equal(parseBudgetSetting(""), null);
  assert.equal(parseBudgetSetting("auto"), null);
  assert.equal(parseBudgetSetting("abc"), null);
  assert.equal(parseBudgetSetting("0"), null);
  assert.equal(parseBudgetSetting("-3"), null);
  assert.equal(parseBudgetSetting("30"), 30);
  assert.equal(parseBudgetSetting(" 12 "), 12);
  assert.equal(parseBudgetSetting("1000"), 500);
  assert.equal(parseBudgetSetting("7.9"), 7);
});

test("a tile is behind when the player dropped pictures or the compatibility buffer is long, not when the phone is quiet", () => {
  const quiet = { fps: 2, dropped: 0, bufferMs: null };
  assert.equal(isBehind(quiet), false, "two pictures a second from a static screen is healthy");
  assert.equal(isBehind({ fps: 10, dropped: 1, bufferMs: null }), true);
  assert.equal(isBehind({ fps: 10, dropped: 0, bufferMs: 150 }), false);
  assert.equal(isBehind({ fps: 10, dropped: 0, bufferMs: 900 }), true);
});
