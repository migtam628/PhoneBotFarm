/** The gestures the page can send to phones. The server keeps the same list (app/services/gestures.py) and plays
 * each one as a fixed set of finger steps; a test keeps the two lists the same. */

export interface GestureInfo {
  key: string;
  label: string;
  hint: string;
}

export const GESTURES: GestureInfo[] = [
  { key: "swipe-up", label: "Swipe up", hint: "Drag a finger up the screen: a feed scrolls on to what comes next" },
  { key: "swipe-down", label: "Swipe down", hint: "Drag a finger down the screen: back up the page, or pull to refresh" },
  { key: "swipe-left", label: "Swipe left", hint: "Drag a finger across to the left: the next page or card" },
  { key: "swipe-right", label: "Swipe right", hint: "Drag a finger across to the right: the page or card before" },
  { key: "tap", label: "Tap", hint: "Touch the middle of the screen once" },
  { key: "double-tap", label: "Double tap", hint: "Touch the middle of the screen twice, quickly" },
  { key: "long-press", label: "Long press", hint: "Hold a finger on the middle of the screen" },
  { key: "pinch-in", label: "Pinch in", hint: "Two fingers move together: zoom out" },
  { key: "pinch-out", label: "Pinch out", hint: "Two fingers move apart: zoom in" },
];

/** Who the Wall's Gestures menu sends to: every phone that is ready and ticked. Warm and hot phones are in the
 * list on purpose, so the server can say why it left them out instead of the menu dropping them without a word. */
export function gestureTargets(phones: { serial: string; state: string }[], unticked: ReadonlySet<string>): string[] {
  return phones.filter((p) => p.state === "device" && !unticked.has(p.serial)).map((p) => p.serial);
}

const phones = (n: number) => `${n} ticked phone${n === 1 ? "" : "s"}`;

/** The line under the gesture buttons: who a gesture goes to. `ticked` is how many other phones are ticked.
 * On the main phone (`main`) the gesture always plays there, and goes to the ticked phones only while
 * "Control all phones" is on (`sync`); on the Wall there is no main phone and it goes to the ticked ones. */
export function gestureTarget(ticked: number, on?: { main: boolean; sync: boolean }): string {
  if (!on?.main) return ticked === 0 ? "No phones are ticked." : `Sends to ${phones(ticked)}.`;
  if (!on.sync) return "Sends to this phone. Turn on the switch above to send to the ticked ones too.";
  return ticked === 0 ? "Sends to this phone. No other phones are ticked." : `Sends to this phone and ${phones(ticked)}.`;
}
