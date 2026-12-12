import test from "node:test";
import assert from "node:assert/strict";
import { annexbToAvcc, fragment, initSegment, spsSize, TIMESCALE } from "../src/stream/fmp4.ts";

// The SPS of server/tests/fixtures/clip.h264: Constrained Baseline, level 3.0, 144x256 (ffprobe).
const SPS = Uint8Array.from(Buffer.from("6742c01eda09086c0440000003004000000f03c58ba8", "hex"));
const PPS = Uint8Array.from([0x68, 0xce, 0x3c, 0x80]);

interface Box {
  type: string;
  size: number;
  body: Uint8Array;
}

/** The boxes at one level of an MP4 byte string. */
function boxes(buf: Uint8Array): Box[] {
  const v = new DataView(buf.buffer, buf.byteOffset, buf.byteLength);
  const out: Box[] = [];
  for (let i = 0; i + 8 <= buf.length; ) {
    const size = v.getUint32(i);
    assert.ok(size >= 8 && i + size <= buf.length, `a box at ${i} says it is ${size} bytes in a ${buf.length}-byte level`);
    out.push({ type: String.fromCharCode(...buf.subarray(i + 4, i + 8)), size, body: buf.subarray(i + 8, i + size) });
    i += size;
  }
  return out;
}
const at = (parent: Uint8Array | Box, ...path: string[]): Box => {
  let inside = parent instanceof Uint8Array ? parent : parent.body;
  let found: Box | undefined;
  for (const t of path) {
    const level = boxes(inside);
    found = level.find((b) => b.type === t);
    assert.ok(found, `no ${t} box (have ${level.map((b) => b.type).join(", ")})`);
    inside = found.body;
  }
  return found!;
};
const u32 = (b: Uint8Array, o: number) => new DataView(b.buffer, b.byteOffset, b.byteLength).getUint32(o);
const u16 = (b: Uint8Array, o: number) => new DataView(b.buffer, b.byteOffset, b.byteLength).getUint16(o);

test("spsSize reads the picture size out of the test clip's SPS", () => {
  assert.deepEqual(spsSize(SPS), { width: 144, height: 256 });
});

test("annexbToAvcc gives each slice a four-byte length, and leaves out the config and access-unit delimiters", () => {
  const data = Uint8Array.from([
    0, 0, 0, 1, 0x09, 0xf0, // access unit delimiter
    0, 0, 0, 1, 0x67, 1, 2, 3, // SPS
    0, 0, 1, 0x68, 9, // PPS
    0, 0, 0, 1, 0x65, 0xaa, 0xbb, // IDR slice
    0, 0, 1, 0x41, 0xcc, // a second slice
  ]);
  assert.deepEqual(Array.from(annexbToAvcc(data)), [0, 0, 0, 3, 0x65, 0xaa, 0xbb, 0, 0, 0, 2, 0x41, 0xcc]);
});

test("the init segment is an ftyp and a moov with the codec config, the size and the timescale", () => {
  const init = initSegment(SPS, PPS);
  const top = boxes(init);
  assert.deepEqual(top.map((b) => b.type), ["ftyp", "moov"]);

  const moov = top[1];
  assert.deepEqual(boxes(moov.body).map((b) => b.type), ["mvhd", "trak", "mvex"]);
  assert.equal(u32(at(moov, "trak", "mdia", "mdhd").body, 12), TIMESCALE);
  assert.equal(String.fromCharCode(...at(moov, "trak", "mdia", "hdlr").body.subarray(8, 12)), "vide");

  // stsd: version/flags and an entry count, then the avc1 entry, whose own boxes start after 78 bytes.
  const stsd = at(moov, "trak", "mdia", "minf", "stbl", "stsd");
  const avc1 = boxes(stsd.body.subarray(8))[0];
  assert.equal(avc1.type, "avc1");
  assert.equal(u16(avc1.body, 24), 144);
  assert.equal(u16(avc1.body, 26), 256);
  const avcC = boxes(avc1.body.subarray(78))[0];
  assert.equal(avcC.type, "avcC");
  assert.deepEqual(Array.from(avcC.body), [
    1, 0x42, 0xc0, 0x1e, 0xff, 0xe1, 0, SPS.length, ...SPS, 1, 0, PPS.length, ...PPS,
  ]);
  assert.equal(at(moov, "mvex", "trex").size, 32);
});

function parseFragment(frag: Uint8Array) {
  const top = boxes(frag);
  assert.deepEqual(top.map((b) => b.type), ["moof", "mdat"]);
  const traf = at(top[0], "traf");
  const trun = at(traf, "trun").body;
  const tfdt = at(traf, "tfdt").body;
  return {
    moofSize: top[0].size,
    sequence: u32(at(top[0], "mfhd").body, 4),
    trackId: u32(at(traf, "tfhd").body, 4),
    tfhdFlags: u32(at(traf, "tfhd").body, 0),
    baseTime: Number(new DataView(tfdt.buffer, tfdt.byteOffset, tfdt.byteLength).getBigUint64(4)),
    trunFlags: u32(trun, 0),
    count: u32(trun, 4),
    dataOffset: u32(trun, 8),
    duration: u32(trun, 12),
    size: u32(trun, 16),
    sampleFlags: u32(trun, 20),
    mdat: top[1].body,
  };
}

test("a key frame fragment carries its sample, its timing and the sync-sample flags", () => {
  const sample = Uint8Array.from([0, 0, 0, 3, 0x65, 0xaa, 0xbb]);
  const f = parseFragment(fragment({ sequence: 7, baseTime: 90000, duration: 3000, key: true, sample }));
  assert.equal(f.sequence, 7);
  assert.equal(f.trackId, 1);
  assert.equal(f.tfhdFlags, 0x020000, "offsets are from the start of the moof");
  assert.equal(f.baseTime, 90000);
  assert.equal(f.trunFlags, 0x000701);
  assert.equal(f.count, 1);
  assert.equal(f.dataOffset, f.moofSize + 8, "the sample starts right after the mdat header");
  assert.equal(f.duration, 3000);
  assert.equal(f.size, sample.length);
  assert.equal(f.sampleFlags, 0x02000000);
  assert.deepEqual(Array.from(f.mdat), Array.from(sample));
});

test("a delta frame fragment is flagged as depending on others and not a sync sample", () => {
  const sample = Uint8Array.from([0, 0, 0, 2, 0x41, 0xcc]);
  const f = parseFragment(fragment({ sequence: 8, baseTime: 93000, duration: 1500, key: false, sample }));
  assert.equal(f.sampleFlags, 0x01010000);
  assert.equal(f.duration, 1500);
  assert.equal(f.baseTime, 93000);
});
