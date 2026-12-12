import test from "node:test";
import assert from "node:assert/strict";
import { copyText } from "../src/clipboard.ts";

test("the modern clipboard is used when the browser has it", async () => {
  const wrote: string[] = [];
  const ok = await copyText("hello", {
    writeText: async (t) => void wrote.push(t),
    legacyCopy: () => assert.fail("the old way must not run"),
  });
  assert.equal(ok, true);
  assert.deepEqual(wrote, ["hello"]);
});

test("a plain http page has no modern clipboard, so the old way is used", async () => {
  const wrote: string[] = [];
  const ok = await copyText("hello", { legacyCopy: (t) => (wrote.push(t), true) });
  assert.equal(ok, true);
  assert.deepEqual(wrote, ["hello"]);
});

test("a refused modern clipboard falls back to the old way", async () => {
  const wrote: string[] = [];
  const ok = await copyText("hello", {
    writeText: async () => {
      throw new Error("denied");
    },
    legacyCopy: (t) => (wrote.push(t), true),
  });
  assert.equal(ok, true);
  assert.deepEqual(wrote, ["hello"]);
});

test("when nothing can copy it says so and does not throw", async () => {
  assert.equal(await copyText("hello", {}), false);
  assert.equal(
    await copyText("hello", {
      writeText: async () => {
        throw new Error("denied");
      },
      legacyCopy: () => {
        throw new Error("blocked");
      },
    }),
    false,
  );
  assert.equal(await copyText("hello", { legacyCopy: () => false }), false);
});
