/** The phones the person has unticked for "Control all phones", kept for this browser tab. New phones start ticked.
 * The wall and the focus view share this list. */
const TICKS_KEY = "pf-sync-unticked";

export function readUnticked(): Set<string> {
  try {
    const raw = JSON.parse(sessionStorage.getItem(TICKS_KEY) ?? "[]");
    return new Set(Array.isArray(raw) ? raw.filter((x) => typeof x === "string") : []);
  } catch {
    return new Set();
  }
}

export function saveUnticked(s: Set<string>) {
  try {
    sessionStorage.setItem(TICKS_KEY, JSON.stringify([...s]));
  } catch {
    /* storage can be unavailable; the ticks then last until the page closes */
  }
}
