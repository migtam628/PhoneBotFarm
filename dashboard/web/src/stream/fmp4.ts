/** Just enough fragmented MP4 to play scrcpy's H.264 through Media Source Extensions.
 *
 * The compatibility path for pages that WebCodecs won't run on (plain http): the player turns the phone's Annex B
 * stream into one init segment (codec config) and then one tiny fragment per frame, and the browser decodes it.
 * One video track, no audio, no edit lists. */
import { splitNalus } from "./annexb.ts";

export const TIMESCALE = 90000;

// ---------------------------------------------------------------- the picture size, from the SPS

class Bits {
  private pos = 0;
  private data: Uint8Array;
  constructor(data: Uint8Array) {
    this.data = data;
  }
  bit(): number {
    const byte = this.data[this.pos >> 3] ?? 0;
    return (byte >> (7 - (this.pos++ & 7))) & 1;
  }
  bits(n: number): number {
    let v = 0;
    for (let i = 0; i < n; i++) v = v * 2 + this.bit();
    return v;
  }
  ue(): number {
    let zeros = 0;
    while (this.bit() === 0 && zeros < 32) zeros++;
    return 2 ** zeros - 1 + this.bits(zeros);
  }
  se(): number {
    const k = this.ue();
    return k % 2 ? (k + 1) / 2 : -k / 2;
  }
}

/** The SPS payload with its emulation-prevention bytes (the 03 in 00 00 03) taken out. */
function rbsp(nal: Uint8Array): Uint8Array {
  const out: number[] = [];
  for (let i = 1; i < nal.length; i++) {
    if (i >= 3 && nal[i] === 3 && nal[i - 1] === 0 && nal[i - 2] === 0) continue;
    out.push(nal[i]);
  }
  return Uint8Array.from(out);
}

const HIGH_PROFILES = new Set([100, 110, 122, 244, 44, 83, 86, 118, 128, 138, 139, 134, 135]);

/** The coded picture size in pixels (after cropping), read from an SPS NAL unit. */
export function spsSize(sps: Uint8Array): { width: number; height: number } {
  const r = new Bits(rbsp(sps));
  const profile = r.bits(8);
  r.bits(8); // constraint flags
  r.bits(8); // level
  r.ue(); // seq_parameter_set_id
  let chroma = 1;
  if (HIGH_PROFILES.has(profile)) {
    chroma = r.ue();
    if (chroma === 3) r.bit(); // separate_colour_plane_flag
    r.ue(); // bit depths
    r.ue();
    r.bit(); // qpprime_y_zero_transform_bypass_flag
    if (r.bit()) {
      for (let i = 0; i < (chroma !== 3 ? 8 : 12); i++) {
        if (!r.bit()) continue;
        let last = 8;
        let next = 8;
        for (let j = 0; j < (i < 6 ? 16 : 64); j++) {
          if (next !== 0) next = (last + r.se() + 256) % 256;
          last = next === 0 ? last : next;
        }
      }
    }
  }
  r.ue(); // log2_max_frame_num_minus4
  const pocType = r.ue();
  if (pocType === 0) r.ue();
  else if (pocType === 1) {
    r.bit();
    r.se();
    r.se();
    for (let n = r.ue(); n > 0; n--) r.se();
  }
  r.ue(); // max_num_ref_frames
  r.bit(); // gaps_in_frame_num_value_allowed_flag
  const mbsWide = r.ue() + 1;
  const mapUnitsHigh = r.ue() + 1;
  const frameMbsOnly = r.bit();
  if (!frameMbsOnly) r.bit(); // mb_adaptive_frame_field_flag
  r.bit(); // direct_8x8_inference_flag
  let width = mbsWide * 16;
  let height = (2 - frameMbsOnly) * mapUnitsHigh * 16;
  if (r.bit()) {
    const left = r.ue();
    const right = r.ue();
    const top = r.ue();
    const bottom = r.ue();
    const unitX = chroma === 0 || chroma === 3 ? 1 : 2;
    const unitY = (chroma === 0 || chroma === 3 || chroma === 2 ? 1 : 2) * (2 - frameMbsOnly);
    width -= unitX * (left + right);
    height -= unitY * (top + bottom);
  }
  return { width, height };
}

// ---------------------------------------------------------------- the samples

/** Annex B slices as MP4 wants them: each NAL unit behind a four-byte length. The config (SPS, PPS) lives in the
 * init segment and the access-unit delimiters carry nothing, so those are left out. */
export function annexbToAvcc(data: Uint8Array): Uint8Array {
  const nalus = splitNalus(data).filter((n) => n.length > 0 && ![7, 8, 9].includes(n[0] & 0x1f));
  const out = new Uint8Array(nalus.reduce((sum, n) => sum + 4 + n.length, 0));
  const view = new DataView(out.buffer);
  let at = 0;
  for (const n of nalus) {
    view.setUint32(at, n.length);
    out.set(n, at + 4);
    at += 4 + n.length;
  }
  return out;
}

// ---------------------------------------------------------------- boxes

const text = (s: string) => Uint8Array.from(s, (c) => c.charCodeAt(0));
const concat = (...parts: Uint8Array[]): Uint8Array => {
  const out = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
  let at = 0;
  for (const p of parts) {
    out.set(p, at);
    at += p.length;
  }
  return out;
};
/** Big-endian numbers: [value, bytes] pairs. */
const nums = (...fields: Array<[number, 1 | 2 | 4]>): Uint8Array => {
  const out = new Uint8Array(fields.reduce((n, f) => n + f[1], 0));
  const view = new DataView(out.buffer);
  let at = 0;
  for (const [value, size] of fields) {
    if (size === 1) view.setUint8(at, value);
    else if (size === 2) view.setUint16(at, value);
    else view.setUint32(at, value >>> 0);
    at += size;
  }
  return out;
};
const zeros = (n: number) => new Uint8Array(n);
const box = (type: string, ...parts: Uint8Array[]): Uint8Array => {
  const body = concat(...parts);
  return concat(nums([body.length + 8, 4]), text(type), body);
};
const fullBox = (type: string, version: number, flags: number, ...parts: Uint8Array[]) =>
  box(type, nums([(version << 24) | flags, 4]), ...parts);

const MATRIX = nums([0x00010000, 4], [0, 4], [0, 4], [0, 4], [0x00010000, 4], [0, 4], [0, 4], [0, 4], [0x40000000, 4]);

function avcC(sps: Uint8Array, pps: Uint8Array): Uint8Array {
  return box(
    "avcC",
    nums([1, 1], [sps[1], 1], [sps[2], 1], [sps[3], 1], [0xff, 1], [0xe1, 1], [sps.length, 2]),
    sps,
    nums([1, 1], [pps.length, 2]),
    pps,
  );
}

/** ftyp and moov for one H.264 video track whose codec config is `sps` and `pps` (NAL units without start codes). */
export function initSegment(sps: Uint8Array, pps: Uint8Array): Uint8Array {
  const { width, height } = spsSize(sps);
  const avc1 = box(
    "avc1",
    zeros(6),
    nums([1, 2], [0, 2], [0, 2]),
    zeros(12),
    nums([width, 2], [height, 2], [0x00480000, 4], [0x00480000, 4], [0, 4], [1, 2]),
    zeros(32),
    nums([0x0018, 2], [0xffff, 2]),
    avcC(sps, pps),
  );
  const empty = (type: string, ...extra: Uint8Array[]) => fullBox(type, 0, 0, nums([0, 4]), ...extra);
  const stbl = box(
    "stbl",
    fullBox("stsd", 0, 0, nums([1, 4]), avc1),
    empty("stts"),
    empty("stsc"),
    fullBox("stsz", 0, 0, nums([0, 4], [0, 4])),
    empty("stco"),
  );
  const minf = box(
    "minf",
    fullBox("vmhd", 0, 1, zeros(8)),
    box("dinf", fullBox("dref", 0, 0, nums([1, 4]), fullBox("url ", 0, 1))),
    stbl,
  );
  const mdia = box(
    "mdia",
    fullBox("mdhd", 0, 0, nums([0, 4], [0, 4], [TIMESCALE, 4], [0, 4], [0x55c4, 2], [0, 2])),
    fullBox("hdlr", 0, 0, nums([0, 4]), text("vide"), zeros(12), text("VideoHandler\0")),
    minf,
  );
  const trak = box(
    "trak",
    fullBox(
      "tkhd",
      0,
      3,
      nums([0, 4], [0, 4], [1, 4], [0, 4], [0, 4]),
      zeros(8),
      nums([0, 2], [0, 2], [0, 2], [0, 2]),
      MATRIX,
      nums([width << 16, 4], [height << 16, 4]),
    ),
    mdia,
  );
  const mvhd = fullBox(
    "mvhd",
    0,
    0,
    nums([0, 4], [0, 4], [TIMESCALE, 4], [0, 4], [0x00010000, 4], [0x0100, 2]),
    zeros(10),
    MATRIX,
    zeros(24),
    nums([2, 4]),
  );
  const mvex = box("mvex", fullBox("trex", 0, 0, nums([1, 4], [1, 4], [0, 4], [0, 4], [0, 4])));
  return concat(
    box("ftyp", text("isom"), nums([0x200, 4]), text("isom"), text("iso6"), text("avc1"), text("mp41")),
    box("moov", mvhd, trak, mvex),
  );
}

export interface FragmentInput {
  sequence: number;
  /** When the frame starts, in TIMESCALE units. */
  baseTime: number;
  /** How long it lasts, in TIMESCALE units. */
  duration: number;
  key: boolean;
  /** One access unit in MP4 form (see annexbToAvcc). */
  sample: Uint8Array;
}

const SAMPLE_KEY = 0x02000000; // depends on nothing
const SAMPLE_DELTA = 0x01010000; // depends on others, not a sync sample

/** A moof and an mdat holding one frame. */
export function fragment(f: FragmentInput): Uint8Array {
  const moof = (dataOffset: number) =>
    box(
      "moof",
      fullBox("mfhd", 0, 0, nums([f.sequence, 4])),
      box(
        "traf",
        fullBox("tfhd", 0, 0x020000, nums([1, 4])), // offsets count from the start of the moof
        fullBox("tfdt", 1, 0, nums([Math.floor(f.baseTime / 2 ** 32), 4], [f.baseTime >>> 0, 4])),
        fullBox(
          "trun",
          0,
          0x000701,
          nums([1, 4], [dataOffset, 4], [f.duration, 4], [f.sample.length, 4], [f.key ? SAMPLE_KEY : SAMPLE_DELTA, 4]),
        ),
      ),
    );
  const head = moof(0);
  return concat(moof(head.length + 8), box("mdat", f.sample));
}
