import test from "node:test";
import assert from "node:assert/strict";
import { isFullScreenLayout, matchShortcut, type FullScreenEnv } from "../src/fullScreen.ts";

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
