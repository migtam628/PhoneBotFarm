import { test } from "node:test";
import assert from "node:assert/strict";
import { codecFromSps, splitNalus, withConfig } from "../src/stream/annexb.ts";

const u8 = (...b: number[]) => Uint8Array.from(b);

test("splitNalus splits a stream that mixes 3- and 4-byte start codes", () => {
  const stream = u8(
    0, 0, 0, 1, 0x67, 1, 2, // SPS, 4-byte start code
    0, 0, 1, 0x68, 3, 4, //    PPS, 3-byte start code
    0, 0, 0, 1, 0x65, 5, 6, 7, // IDR slice
  );
  const nalus = splitNalus(stream);
  assert.deepEqual(nalus.map((n) => Array.from(n)), [
    [0x67, 1, 2],
    [0x68, 3, 4],
    [0x65, 5, 6, 7],
  ]);
});

test("the zero that makes a start code four bytes long is not part of the previous unit", () => {
  const nalus = splitNalus(u8(0, 0, 1, 0x41, 9, 9, 0, 0, 0, 1, 0x41, 8));
  assert.deepEqual(nalus.map((n) => Array.from(n)), [[0x41, 9, 9], [0x41, 8]]);
});

test("splitNalus on nothing, or on bytes with no start code, finds no units", () => {
  assert.deepEqual(splitNalus(new Uint8Array(0)), []);
  assert.deepEqual(splitNalus(u8(1, 2, 3, 4)), []);
});

test("codecFromSps builds the codec string from the SPS of the test clip", () => {
  // The SPS of server/tests/fixtures/clip.h264. ffprobe calls it h264 Constrained Baseline, level 30,
  // which is avc1.42c01e: profile_idc 0x42, constraint flags 0xc0, level_idc 0x1e.
  const sps = Uint8Array.from(Buffer.from("6742c01eda09086c0440000003004000000f03c58ba8", "hex"));
  assert.equal(codecFromSps(sps), "avc1.42c01e");
});

test("codecFromSps pads single digits", () => {
  assert.equal(codecFromSps(u8(0x67, 0x64, 0x00, 0x0a)), "avc1.64000a");
});

test("withConfig puts the config in front of a key frame", () => {
  const out = withConfig(u8(0, 0, 0, 1, 0x67, 1), u8(0, 0, 0, 1, 0x65, 2));
  assert.deepEqual(Array.from(out), [0, 0, 0, 1, 0x67, 1, 0, 0, 0, 1, 0x65, 2]);
});
