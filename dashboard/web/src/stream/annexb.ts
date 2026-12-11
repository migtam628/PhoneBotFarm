/** Annex B is how scrcpy's H.264 comes off the phone: NAL units, each behind a 00 00 01 or 00 00 00 01
 * start code. WebCodecs is given the same bytes (no `description`), so all this layer does is find the units
 * and put the codec config in front of a key frame. */

/** The NAL units of an Annex B stream, without their start codes. Views into `data`, not copies. */
export function splitNalus(data: Uint8Array): Uint8Array[] {
  const starts: number[] = []; // where each unit's own bytes begin
  const codes: number[] = []; // where its start code begins
  for (let i = 0; i + 2 < data.length; i++) {
    if (data[i] === 0 && data[i + 1] === 0 && data[i + 2] === 1) {
      codes.push(i);
      starts.push(i + 3);
      i += 2;
    }
  }
  return starts.map((start, n) => {
    let end = n + 1 < codes.length ? codes[n + 1] : data.length;
    while (end > start && data[end - 1] === 0) end--; // the zero of a 4-byte start code, or padding
    return data.subarray(start, end);
  });
}

/** The codec string for a decoder, from an SPS NAL unit: `sps[0]` is the NAL header, and the next three
 * bytes are profile_idc, the constraint flags and level_idc, which is exactly what "avc1.PPCCLL" spells. */
export function codecFromSps(sps: Uint8Array): string {
  const hex = (b: number) => b.toString(16).padStart(2, "0");
  return "avc1." + hex(sps[1]) + hex(sps[2]) + hex(sps[3]);
}

/** A key frame with the codec config (SPS and PPS) in front of it, which is what a decoder needs to start. */
export function withConfig(config: Uint8Array, key: Uint8Array): Uint8Array {
  const out = new Uint8Array(config.length + key.length);
  out.set(config, 0);
  out.set(key, config.length);
  return out;
}
