import { test } from "node:test";
import assert from "node:assert/strict";
import { androidKey } from "../src/stream/keymap.ts";

const k = (code: string, key: string, mods: { ctrlKey?: boolean; metaKey?: boolean; altKey?: boolean } = {}) =>
  androidKey({ code, key, ctrlKey: false, metaKey: false, altKey: false, ...mods });

test("the keys that mean something on a phone", () => {
  const table: [string, string, number][] = [
    ["Enter", "Enter", 66],
    ["NumpadEnter", "Enter", 66],
    ["Backspace", "Backspace", 67],
    ["Tab", "Tab", 61],
    ["Escape", "Escape", 4], // back
    ["ArrowUp", "ArrowUp", 19],
    ["ArrowDown", "ArrowDown", 20],
    ["ArrowLeft", "ArrowLeft", 21],
    ["ArrowRight", "ArrowRight", 22],
    ["Home", "Home", 3],
    ["Delete", "Delete", 112],
    ["Space", " ", 62],
    ["PageUp", "PageUp", 92],
    ["PageDown", "PageDown", 93],
  ];
  for (const [code, key, want] of table) assert.equal(k(code, key), want, code);
});

test("printable characters travel as text, not as key codes", () => {
  assert.equal(k("KeyA", "a"), null);
  assert.equal(k("KeyA", "A"), null);
  assert.equal(k("Digit5", "5"), null);
  assert.equal(k("Semicolon", ";"), null);
  assert.equal(k("KeyN", "ñ"), null);
});

test("browser shortcuts stay with the browser", () => {
  assert.equal(k("KeyR", "r", { ctrlKey: true }), null);
  assert.equal(k("KeyV", "v", { ctrlKey: true }), null);
  assert.equal(k("KeyV", "v", { metaKey: true }), null);
  assert.equal(k("Tab", "Tab", { altKey: true }), null);
  assert.equal(k("Enter", "Enter", { ctrlKey: true }), null);
  assert.equal(k("F5", "F5"), null);
  assert.equal(k("F12", "F12"), null);
});
