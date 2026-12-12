import test from "node:test";
import assert from "node:assert/strict";
import { canStream } from "../src/streamable.ts";

const phone = (state: string, temp_level: string) => ({ state, temp_level });

test("a ready phone that is not warm can stream", () => {
  assert.equal(canStream(phone("device", "ok")), true);
  assert.equal(canStream(phone("device", "unknown")), true);
});

test("warm, hot and not-ready phones are left off the live wall, as the server does", () => {
  assert.equal(canStream(phone("device", "warm")), false);
  assert.equal(canStream(phone("device", "hot")), false);
  assert.equal(canStream(phone("offline", "ok")), false);
  assert.equal(canStream(phone("missing", "unknown")), false);
  assert.equal(canStream(phone("unauthorized", "ok")), false);
});
