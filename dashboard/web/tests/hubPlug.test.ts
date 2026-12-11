import { test } from "node:test";
import assert from "node:assert/strict";
import { bannerFor } from "../src/hubPlug.ts";

test("no banner until three phones are off at once", () => {
  assert.equal(bannerFor(0, true), null);
  assert.equal(bannerFor(2, true), null);
  assert.equal(bannerFor(2, false), null);
});

test("with a smart plug the banner suggests a power cycle", () => {
  const text = bannerFor(3, true);
  assert.ok(text && /power/i.test(text) && text.includes("3"), String(text));
});

test("without one the banner points to Settings", () => {
  const text = bannerFor(10, false);
  assert.ok(text && text.includes("Settings") && text.includes("10"), String(text));
});
