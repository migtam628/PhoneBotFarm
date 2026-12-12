import test from "node:test";
import assert from "node:assert/strict";
import { diagnosticsText, type DiagnosticsInput } from "../src/stream/diagnostics.ts";
import type { HostInfo, Phone } from "../src/api.ts";

// Full objects, as the API sends them, with the things that must never be copied: serial, label, host name, addresses.
const phone = {
  serial: "RF8N50P3STZ",
  label: "Rack A phone 3",
  port: "A3",
  state: "device",
  model: "SM-A166U",
  android: "15",
  battery: 87,
  temp: 36.5,
  temp_level: "ok",
  hint: "",
  has_thumb: true,
} as Phone;

const host = {
  platform: "mac",
  hostname: "macmini.lan",
  lan_ip: "192.168.1.50",
  uptime: 1000,
  load: [0.5, 0.4, 0.3],
  cpus: 8,
  memory: { total: 16e9, used: 8e9 },
  disk: { total: 1, used: 1 },
  cpu_temp: null,
  adb_version: "37.0.0",
  scrcpy_server: "5.0.1",
  services: [],
  stf: { installed: false, containers: [] },
  tailscale: { installed: true, connected: true, ip: "100.64.1.2" },
} as HostInfo;

const base: DiagnosticsInput = {
  stats: { fps: 24, dropped: 0, rttMs: 31, engine: "mse", bufferMs: 126 },
  fallback: "",
  browser: { userAgent: "Mozilla/5.0 (Macintosh) Chrome/131", secure: false, webcodecs: false, mse: true },
  phone,
  host,
  dashboardVersion: "1.0.0",
};

test("the report names what was measured, in plain lines", () => {
  const text = diagnosticsText(base);
  assert.match(text, /^PhoneBotFarm live control diagnostics$/m);
  assert.match(text, /^Video: compatibility video, 126 ms buffered$/m);
  assert.match(text, /^Speed: 24 frames a second, link delay 31 ms$/m);
  assert.match(text, /^Page: plain http \(no secure page\)$/m);
  assert.match(text, /^Browser: Mozilla\/5\.0 \(Macintosh\) Chrome\/131$/m);
  assert.match(text, /^Browser video support: WebCodecs no, MediaSource H\.264 yes$/m);
  assert.match(text, /^Phone: SM-A166U, Android 15, battery 87%, 36\.5 C$/m);
  assert.match(text, /^Computer: mac, 8 CPUs, adb 37\.0\.0, scrcpy server 5\.0\.1, dashboard 1\.0\.0$/m);
});

test("the report never carries a serial, a name, an address or a host name", () => {
  const text = diagnosticsText(base);
  for (const secret of ["RF8N50P3STZ", "Rack A phone 3", "macmini", "192.168", "100.64", "A3"]) {
    assert.ok(!text.includes(secret), `${secret} leaked into the report`);
  }
});

test("a secure page and the fast engine read plainly", () => {
  const text = diagnosticsText({
    ...base,
    stats: { fps: 60, dropped: 0, rttMs: null, engine: "webcodecs", bufferMs: null },
    browser: { ...base.browser, secure: true, webcodecs: true },
  });
  assert.match(text, /^Video: fast video$/m);
  assert.match(text, /^Speed: 60 frames a second$/m);
  assert.match(text, /^Page: secure \(https\)$/m);
});

test("when live video is off the report says why and has no speed line", () => {
  const text = diagnosticsText({ ...base, stats: null, fallback: "This browser cannot play it." });
  assert.match(text, /^Video: off - This browser cannot play it\.$/m);
  assert.ok(!/^Speed:/m.test(text));
});

test("before the first picture there is nothing to measure yet", () => {
  const text = diagnosticsText({ ...base, stats: null });
  assert.match(text, /^Video: no picture yet$/m);
});

test("facts that could not be fetched are said to be missing, not guessed", () => {
  const text = diagnosticsText({ ...base, host: null, dashboardVersion: null });
  assert.match(text, /^Computer: not available$/m);
});

test("a phone with no temperature or battery reading leaves those out", () => {
  const text = diagnosticsText({ ...base, phone: { ...phone, battery: null, temp: null } });
  assert.match(text, /^Phone: SM-A166U, Android 15$/m);
});

test("a phone whose live video keeps failing to start says so instead of showing a speed", () => {
  const text = diagnosticsText({
    ...base,
    stats: { fps: 0, dropped: 0, rttMs: 1, engine: "webcodecs", bufferMs: null },
    problem: "The phone's scrcpy server didn't start: Aborted. Phone log: F/libc: Fatal signal 6 (SIGABRT)",
  });
  assert.match(text, /^Video: not running - The phone's scrcpy server didn't start: Aborted\. Phone log: F\/libc: Fatal signal 6 \(SIGABRT\)$/m);
  assert.ok(!/^Speed:/m.test(text), "no speed line for video that is not running");
});

test("a problem the page has already turned into 'Video: off' is not said twice", () => {
  const text = diagnosticsText({ ...base, stats: null, fallback: "No encoder.", problem: "No encoder." });
  assert.equal(text.match(/No encoder\./g)?.length, 1);
});

test("a serial or an address inside a problem or a reason is masked before it can be pasted", () => {
  for (const key of ["problem", "fallback"] as const) {
    const text = diagnosticsText({ ...base, [key]: "RF8N50P3STZ refused 192.168.1.50 and aa:bb:cc:dd:ee:ff, also 100.64.1.2" });
    for (const secret of ["RF8N50P3STZ", "192.168.1.50", "aa:bb:cc:dd:ee:ff", "100.64.1.2"]) assert.ok(!text.includes(secret), `${secret} leaked via ${key}`);
    assert.match(text, /<phone> refused <address> and <address>, also <address>/);
  }
});
