import { test } from "node:test";
import assert from "node:assert/strict";
import { skipReasonText, syncSummary } from "../src/stream/sync.ts";

test("every reason a phone can be left out has plain words", () => {
  assert.equal(skipReasonText("warm"), "too warm");
  assert.equal(skipReasonText("offline"), "offline");
  assert.equal(skipReasonText("waiting"), "reconnecting");
  assert.equal(skipReasonText("rotated"), "rotated");
  assert.equal(skipReasonText("limit"), "too many streams");
  assert.equal(skipReasonText("start-failed"), "could not start");
  assert.equal(skipReasonText("something-new"), "skipped");
});

test("the banner counts the main phone and not the skipped ones", () => {
  assert.equal(syncSummary(9, 0), "Controlling 10 phones");
  assert.equal(syncSummary(9, 2), "Controlling 8 phones, 2 skipped");
  assert.equal(syncSummary(0, 0), "Controlling 1 phone");
  assert.equal(syncSummary(1, 0), "Controlling 2 phones");
  assert.equal(syncSummary(1, 1), "Controlling 1 phone, 1 skipped");
});

test("the banner never counts below the main phone", () => {
  assert.equal(syncSummary(2, 5), "Controlling 1 phone, 5 skipped");
});
