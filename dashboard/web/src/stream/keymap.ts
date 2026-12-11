/** Keys that mean something to a phone and are not text. Letters, digits and punctuation are not here:
 * they travel as text, so a keyboard layout the phone doesn't know still types the right character.
 * Anything held with Ctrl, Alt or the Meta key is the browser's own (Ctrl+R, Ctrl+V, Alt+Tab), so it is not sent. */
const KEYS: Record<string, number> = {
  Enter: 66,
  NumpadEnter: 66,
  Backspace: 67,
  Tab: 61,
  Escape: 4, // Android's Back
  ArrowUp: 19,
  ArrowDown: 20,
  ArrowLeft: 21,
  ArrowRight: 22,
  Home: 3,
  Delete: 112,
  Space: 62,
  PageUp: 92,
  PageDown: 93,
};

export function androidKey(e: { code: string; key: string; ctrlKey: boolean; metaKey: boolean; altKey: boolean }): number | null {
  if (e.ctrlKey || e.metaKey || e.altKey) return null;
  return KEYS[e.code] ?? null;
}
