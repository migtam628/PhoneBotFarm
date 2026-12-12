/** What the page can see of its window and screen. */
export interface FullScreenEnv {
  /** document.fullscreenElement is set (the Fullscreen API). */
  fullscreenElement: boolean;
  /** matchMedia("(display-mode: fullscreen)") matches (an installed app or a kiosk window). */
  displayModeFullscreen: boolean;
  innerWidth: number;
  innerHeight: number;
  screenWidth: number;
  screenHeight: number;
  /** The person switched the layout on by hand (the Full screen button or shortcut). */
  manual: boolean;
}

/** A window this close to the screen's size (in pixels) counts as full screen: the Mac green button and F11 do not
 * always set the Fullscreen API's flag, but the window then fills the screen. */
const FILL_SLACK = 2;

/** The full-screen layout has up to three columns (phones, the phone, tools): below this window width the normal
 * layout is better whatever asked for the other, so a narrow window or a phone's browser never gets it. */
export const MIN_FULL_SCREEN_WIDTH = 768;

/** Whether the Focus tools panel starts open: only when the window is wide enough for the phone beside it. */
export function toolsOpenByDefault(innerWidth: number): boolean {
  return innerWidth >= 1100;
}

/** Height the full-screen Focus keeps for what is not the phone: the controls bar, and the buttons, the figures line and
 * Copy diagnostics under the picture. */
const RESERVED_HEIGHT = "11rem";
/** The bezel around the picture: 2 x 0.625rem of padding and 2 x 4px of border (the markup in Screen.tsx). */
const BEZEL = "1.25rem + 8px";
/** The shape of an ordinary phone, used until the stream says what the real one is. */
const ORDINARY_SHAPE = 9 / 19.5;

/** The width of the bezel round the phone's picture in the full-screen Focus: as wide as the height left under the controls
 * asks for at the phone's shape, but never wider than the space it is in. The width is spelled out because a browser that
 * works a box's width out from its height alone (Safari does not) squeezes a box with only a height and a shape to nothing.
 * The picture inside takes this width and gets its height from the shape, so it keeps its shape in tight space too. */
export function fullScreenPhoneWidth(shape: { w: number; h: number } | null): string {
  const known = shape !== null && Number.isFinite(shape.w) && Number.isFinite(shape.h) && shape.w > 0 && shape.h > 0;
  const ratio = known ? shape.w / shape.h : ORDINARY_SHAPE;
  return `min(calc((100dvh - ${RESERVED_HEIGHT}) * ${Number(ratio.toFixed(4))} + ${BEZEL}), 100%)`;
}

export function isFullScreenLayout(e: FullScreenEnv): boolean {
  if (e.innerWidth > 0 && e.innerWidth < MIN_FULL_SCREEN_WIDTH) return false;
  if (e.fullscreenElement || e.displayModeFullscreen || e.manual) return true;
  if (e.screenWidth <= 0 || e.screenHeight <= 0 || e.innerWidth <= 0 || e.innerHeight <= 0) return false;
  return e.screenWidth - e.innerWidth <= FILL_SLACK && e.screenHeight - e.innerHeight <= FILL_SLACK;
}

export type Shortcut = "wall" | "focus" | "fullscreen" | "prev" | "next";

const SHORTCUTS: Record<string, Shortcut> = {
  Digit1: "wall",
  Digit2: "focus",
  KeyF: "fullscreen",
  BracketLeft: "prev",
  BracketRight: "next",
};

/** Ctrl+Alt+1 Wall, +2 Focus, +F full-screen layout, +[ and +] previous and next phone. Matched on the physical key
 * (`code`), so it works on every keyboard layout, and never while AltGraph is down (AltGr+key types a character on
 * many layouts, and browsers report it as Ctrl+Alt). Meta is left to the system. */
export function matchShortcut(e: { ctrlKey: boolean; altKey: boolean; metaKey: boolean; altGraph: boolean; code: string }): Shortcut | null {
  if (!e.ctrlKey || !e.altKey || e.metaKey || e.altGraph) return null;
  return SHORTCUTS[e.code] ?? null;
}
