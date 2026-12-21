/** The wire format between the dashboard server and the browser (server side: app/services/stream.py).
 *
 * Frames are binary:   kind u8 | pts_us u64 big-endian | data       0 config, 1 key frame, 2 delta frame
 *                      3 | width u32 | height u32                   the picture size (first, and after a turn)
 * Events are JSON text: hello, status, closed, pong, sync.
 * Input goes back as JSON text; the builders below make exactly the strings the server reads. */

export type Frame =
  | { kind: "session"; width: number; height: number }
  | { kind: "config" | "key" | "delta"; ptsUs: number; data: Uint8Array };

const KINDS = ["config", "key", "delta"] as const;

export function parseFrame(buf: ArrayBuffer): Frame {
  if (buf.byteLength < 1) throw new Error("empty frame");
  const v = new DataView(buf);
  const kind = v.getUint8(0);
  if (kind === 3) {
    if (buf.byteLength < 9) throw new Error("short session packet");
    return { kind: "session", width: v.getUint32(1), height: v.getUint32(5) };
  }
  if (kind > 2 || buf.byteLength < 9) throw new Error(`bad frame (kind ${kind}, ${buf.byteLength} bytes)`);
  return { kind: KINDS[kind], ptsUs: Number(v.getBigUint64(1)), data: new Uint8Array(buf, 9) };
}

export type SkipReason = { serial: string; reason: string };
export type StreamEvent =
  | { t: "hello"; name: string; profile: "wall" | "focus" }
  | { t: "status"; state: string }
  | { t: "closed"; reason: string; detail: string }
  | { t: "pong"; n: number }
  | { t: "sync"; active: string[]; skipped: SkipReason[] };

const isStrings = (a: unknown): a is string[] => Array.isArray(a) && a.every((x) => typeof x === "string");

/** One event from the server, or null for anything this page does not understand (a newer server may say more). */
export function parseEvent(text: string): StreamEvent | null {
  let m: Record<string, unknown>;
  try {
    const parsed = JSON.parse(text);
    if (parsed === null || typeof parsed !== "object" || Array.isArray(parsed)) return null;
    m = parsed;
  } catch {
    return null;
  }
  switch (m.t) {
    case "hello":
      return typeof m.name === "string" && (m.profile === "wall" || m.profile === "focus")
        ? { t: "hello", name: m.name, profile: m.profile }
        : null;
    case "status":
      return typeof m.state === "string" ? { t: "status", state: m.state } : null;
    case "closed":
      return typeof m.reason === "string" && typeof m.detail === "string"
        ? { t: "closed", reason: m.reason, detail: m.detail }
        : null;
    case "pong":
      return typeof m.n === "number" ? { t: "pong", n: m.n } : null;
    case "sync": {
      const skipped = m.skipped;
      const ok =
        isStrings(m.active) &&
        Array.isArray(skipped) &&
        skipped.every((s) => s && typeof s.serial === "string" && typeof s.reason === "string");
      return ok
        ? {
            t: "sync",
            active: m.active as string[],
            skipped: (skipped as SkipReason[]).map((s) => ({ serial: s.serial, reason: s.reason })),
          }
        : null;
    }
    default:
      return null;
  }
}

// Positions are fractions of the picture. Four decimals is finer than any phone screen.
const frac = (v: number) => Math.round(v * 10000) / 10000;

export const touchMsg = (a: "down" | "move" | "up", id: number, x: number, y: number) =>
  JSON.stringify({ t: "touch", a, id, x: frac(x), y: frac(y) });
export const scrollMsg = (x: number, y: number, dx: number, dy: number) =>
  JSON.stringify({ t: "scroll", x: frac(x), y: frac(y), dx, dy });
export const keyMsg = (a: "down" | "up", code: number) => JSON.stringify({ t: "key", a, code });
export const textMsg = (s: string) => JSON.stringify({ t: "text", s });
export const pasteMsg = (s: string) => JSON.stringify({ t: "paste", s });
export const wakeMsg = () => JSON.stringify({ t: "wake" });
export const gestureMsg = (g: string) => JSON.stringify({ t: "gesture", g });
export const pingMsg = (n: number) => JSON.stringify({ t: "ping", n });
export const syncMsg = (serials: string[]) => JSON.stringify({ t: "sync", serials });
