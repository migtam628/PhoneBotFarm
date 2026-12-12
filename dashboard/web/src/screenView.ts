/** Which Screen view was used last (the wall or one phone in focus), and which phone, remembered in this browser. */
export type ScreenView = "wall" | "focus";

const VIEW_KEY = "pf-screen-view";
const LAST_KEY = "pf-screen-last";

export function parseView(raw: string | null): ScreenView {
  return raw === "focus" ? "focus" : "wall";
}

/** Where the Screen link in the sidebar goes. `/screen` is always the wall. */
export function screenTarget(view: ScreenView, last: string | null): string {
  return view === "focus" && last ? `/screen/${encodeURIComponent(last)}` : "/screen";
}

/** The phone to open when switching to focus: the one last in focus if it is still ready, else the first ready one. */
export function pickFocus(last: string | null, ready: string[]): string | null {
  if (last && ready.includes(last)) return last;
  return ready[0] ?? null;
}

/** The phone before (-1) or after (+1) `current` among the ready phones, wrapping around. */
export function neighbor(ready: string[], current: string, step: 1 | -1): string | null {
  if (!ready.length) return null;
  const i = ready.indexOf(current);
  if (i < 0) return step === 1 ? ready[0] : ready[ready.length - 1];
  return ready[(i + step + ready.length) % ready.length];
}

export function readView(): ScreenView {
  try {
    return parseView(localStorage.getItem(VIEW_KEY));
  } catch {
    return "wall";
  }
}
export function writeView(v: ScreenView) {
  try {
    localStorage.setItem(VIEW_KEY, v);
  } catch {
    /* storage can be unavailable; the view then lasts until the page closes */
  }
}
export function readLast(): string | null {
  try {
    return localStorage.getItem(LAST_KEY);
  } catch {
    return null;
  }
}
export function writeLast(serial: string) {
  try {
    localStorage.setItem(LAST_KEY, serial);
  } catch {
    /* as above */
  }
}
