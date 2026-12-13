import test from "node:test";
import assert from "node:assert/strict";
import { cockpitPhoneWidth, isFullScreenLayout, matchShortcut, toolsOpenByDefault, type FullScreenEnv } from "../src/fullScreen.ts";

const window1080: FullScreenEnv = {
  fullscreenElement: false,
  displayModeFullscreen: false,
  innerWidth: 1700,
  innerHeight: 900,
  screenWidth: 1920,
  screenHeight: 1080,
  manual: false,
};

test("an ordinary window is not the full-screen layout", () => {
  assert.equal(isFullScreenLayout(window1080), false);
});

test("the Fullscreen API, the fullscreen display mode, and the manual toggle each turn it on", () => {
  assert.equal(isFullScreenLayout({ ...window1080, fullscreenElement: true }), true);
  assert.equal(isFullScreenLayout({ ...window1080, displayModeFullscreen: true }), true);
  assert.equal(isFullScreenLayout({ ...window1080, manual: true }), true);
});

test("a window that fills the screen to within 2 px is full screen (the Mac green button, F11)", () => {
  assert.equal(isFullScreenLayout({ ...window1080, innerWidth: 1920, innerHeight: 1080 }), true);
  assert.equal(isFullScreenLayout({ ...window1080, innerWidth: 1918, innerHeight: 1079 }), true);
  assert.equal(isFullScreenLayout({ ...window1080, innerWidth: 1917, innerHeight: 1080 }), false);
  assert.equal(isFullScreenLayout({ ...window1080, innerWidth: 1920, innerHeight: 1077 }), false);
});

test("an unmeasured screen is never taken for full screen", () => {
  assert.equal(isFullScreenLayout({ ...window1080, innerWidth: 0, innerHeight: 0, screenWidth: 0, screenHeight: 0 }), false);
});

test("a window narrower than 768 px never gets the full-screen layout, whatever asks for it", () => {
  const narrow = { ...window1080, innerWidth: 700, innerHeight: 900 };
  assert.equal(isFullScreenLayout({ ...narrow, manual: true }), false);
  assert.equal(isFullScreenLayout({ ...narrow, fullscreenElement: true }), false);
  assert.equal(isFullScreenLayout({ ...narrow, displayModeFullscreen: true }), false);
  assert.equal(isFullScreenLayout({ ...narrow, screenWidth: 700, screenHeight: 900 }), false);
  assert.equal(isFullScreenLayout({ ...window1080, innerWidth: 768, manual: true }), true);
});

test("the tools panel starts open only when three columns fit: 1100 px and wider", () => {
  assert.equal(toolsOpenByDefault(1099), false);
  assert.equal(toolsOpenByDefault(1100), true);
  assert.equal(toolsOpenByDefault(1920), true);
  assert.equal(toolsOpenByDefault(800), false);
});

const keys = { ctrlKey: true, altKey: true, metaKey: false, altGraph: false };

test("Ctrl+Alt with 1, 2, F, [ and ] are the five shortcuts", () => {
  assert.equal(matchShortcut({ ...keys, code: "Digit1" }), "wall");
  assert.equal(matchShortcut({ ...keys, code: "Digit2" }), "focus");
  assert.equal(matchShortcut({ ...keys, code: "KeyF" }), "fullscreen");
  assert.equal(matchShortcut({ ...keys, code: "BracketLeft" }), "prev");
  assert.equal(matchShortcut({ ...keys, code: "BracketRight" }), "next");
});

test("nothing else matches: not without Ctrl or Alt, not with Meta or AltGraph, not other keys", () => {
  assert.equal(matchShortcut({ ...keys, ctrlKey: false, code: "Digit1" }), null);
  assert.equal(matchShortcut({ ...keys, altKey: false, code: "Digit1" }), null);
  assert.equal(matchShortcut({ ...keys, metaKey: true, code: "Digit1" }), null);
  assert.equal(matchShortcut({ ...keys, altGraph: true, code: "Digit1" }), null, "AltGr+key types a character on many layouts");
  assert.equal(matchShortcut({ ...keys, code: "KeyA" }), null);
  assert.equal(matchShortcut({ ...keys, code: "Digit3" }), null);
  assert.equal(matchShortcut({ ...keys, code: "" }), null);
});

test("the phone's box in the full-screen Focus gets an explicit width, never one a browser has to work out from the height", () => {
  // the height left under the bar and the page's padding, times the phone's shape, plus the bezel round the picture
  assert.equal(cockpitPhoneWidth({ w: 1080, h: 2340 }), "min(calc((100dvh - 5.75rem - 8px) * 0.4615 + 1.25rem + 8px), 55vw)");
  assert.equal(cockpitPhoneWidth({ w: 2340, h: 1080 }), "min(calc((100dvh - 5.75rem - 8px) * 2.1667 + 1.25rem + 8px), 55vw)");
});

test("without a known shape, or with a nonsense one, the box uses an ordinary phone's shape", () => {
  const ordinary = cockpitPhoneWidth({ w: 9, h: 19.5 });
  assert.equal(cockpitPhoneWidth(null), ordinary);
  assert.equal(cockpitPhoneWidth({ w: 0, h: 2340 }), ordinary);
  assert.equal(cockpitPhoneWidth({ w: 1080, h: 0 }), ordinary);
  assert.equal(cockpitPhoneWidth({ w: Number.NaN, h: 2340 }), ordinary);
});

test("the width never takes more than 55% of the window, so a phone turned sideways leaves room for the others", () => {
  for (const shape of [null, { w: 1080, h: 2340 }, { w: 2340, h: 1080 }, { w: 1, h: 1 }]) assert.match(cockpitPhoneWidth(shape), /, 55vw\)$/);
});
