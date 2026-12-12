/** The text behind "Copy diagnostics": what the Screen page measured, in plain lines, safe to paste anywhere.
 *
 *  It takes the whole phone and computer records the API sends and picks only the facts below, so a serial,
 *  a label, a host name or an address cannot end up in the report by accident. */
import type { HostInfo, Phone } from "../api";
import { describeVideo, type StreamStats } from "./player.ts";

export interface DiagnosticsInput {
  /** Latest numbers from the player; null before the first picture. */
  stats: StreamStats | null;
  /** Why live video is off (the page shows screenshots instead), or "" while it is on. */
  fallback: string;
  browser: { userAgent: string; secure: boolean; webcodecs: boolean; mse: boolean };
  phone: Phone;
  /** The computer running the dashboard, or null when it could not be asked. */
  host: HostInfo | null;
  dashboardVersion: string | null;
}

const yesNo = (v: boolean) => (v ? "yes" : "no");

export function diagnosticsText(i: DiagnosticsInput): string {
  const lines = ["PhoneBotFarm live control diagnostics"];

  if (i.fallback) lines.push(`Video: off - ${i.fallback}`);
  else if (i.stats) lines.push(`Video: ${describeVideo(i.stats.engine, i.stats.bufferMs)}`);
  else lines.push("Video: no picture yet");
  if (i.stats && !i.fallback)
    lines.push(`Speed: ${i.stats.fps} frames a second${i.stats.rttMs != null ? `, link delay ${i.stats.rttMs} ms` : ""}`);

  lines.push(`Page: ${i.browser.secure ? "secure (https)" : "plain http (no secure page)"}`);
  lines.push(`Browser: ${i.browser.userAgent}`);
  lines.push(`Browser video support: WebCodecs ${yesNo(i.browser.webcodecs)}, MediaSource H.264 ${yesNo(i.browser.mse)}`);

  const p = i.phone;
  const phone = [p.model || "unknown model", p.android ? `Android ${p.android}` : null, p.battery != null ? `battery ${p.battery}%` : null, p.temp != null ? `${p.temp} C` : null];
  lines.push(`Phone: ${phone.filter(Boolean).join(", ")}`);

  const h = i.host;
  const computer = [
    h ? (h.platform ?? "unknown system") : null,
    h ? `${h.cpus} CPUs` : null,
    h ? `adb ${h.adb_version}` : null,
    h?.scrcpy_server ? `scrcpy server ${h.scrcpy_server}` : null,
    i.dashboardVersion ? `dashboard ${i.dashboardVersion}` : null,
  ].filter(Boolean);
  lines.push(`Computer: ${computer.length ? computer.join(", ") : "not available"}`);

  return lines.join("\n") + "\n";
}
