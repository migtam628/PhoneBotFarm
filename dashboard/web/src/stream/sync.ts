/** Words for sync control, the "Control all phones" switch in the focus view. */

const REASONS: Record<string, string> = {
  warm: "too warm",
  offline: "offline",
  waiting: "reconnecting",
  rotated: "rotated",
  limit: "too many streams",
  "start-failed": "could not start",
};

/** Why a phone is left out, in plain words. */
export const skipReasonText = (reason: string): string => REASONS[reason] ?? "skipped";

/** The banner. `followers` is how many other phones are ticked; the main phone always counts, skipped ones do not. */
export function syncSummary(followers: number, skipped: number): string {
  const n = 1 + Math.max(0, followers - skipped);
  return `Controlling ${n} phone${n === 1 ? "" : "s"}${skipped > 0 ? `, ${skipped} skipped` : ""}`;
}
