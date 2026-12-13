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

/** "Tick all": the listed phones come back; choices about other phones stay. Gives a new set. */
export function tickAllOf(unticked: Set<string>, listed: string[]): Set<string> {
  const gone = new Set(listed);
  return new Set([...unticked].filter((s) => !gone.has(s)));
}

/** "Tick none": the listed phones are left out, with the ones that already were. Gives a new set. */
export function tickNoneOf(unticked: Set<string>, listed: string[]): Set<string> {
  return new Set([...unticked, ...listed]);
}
