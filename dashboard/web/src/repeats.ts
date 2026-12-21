/** Repeating gestures: the same gesture on the same phones every so many seconds, kept by the server until stopped.
 * The limits are the server's (app/services/repeats.py); a test keeps them the same. */

export const DEFAULT_EVERY = 30;
export const MIN_EVERY = 5;
export const MAX_EVERY = 3600;

export interface RepeatRun {
  at: number;
  ok: number;
  total: number;
  /** Why the first phone that was left out was left out, if any was. */
  problem: string | null;
  message: string;
}

export interface Repeat {
  id: string;
  gesture: string;
  label: string;
  serials: string[];
  every: number;
  runs: number;
  running: boolean;
  last: RepeatRun | null;
  /** Seconds until the next run, as of the last answer. */
  next_in: number;
}

const LIMITS = `Pick between ${MIN_EVERY} and ${MAX_EVERY} seconds.`;

/** The gap typed in the box, or null if it isn't a number the server will take. */
export function parseEvery(text: string): number | null {
  const t = text.trim();
  if (!/^\d+(\.\d+)?$/.test(t)) return null;
  const n = Number(t);
  return Number.isFinite(n) && n >= MIN_EVERY && n <= MAX_EVERY ? n : null;
}

export function everyProblem(text: string): string {
  return parseEvery(text) === null ? LIMITS : "";
}

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

export function repeatTitle(r: Pick<Repeat, "label" | "every" | "serials">): string {
  return `${r.label} every ${plural(r.every, "second", "seconds")} on ${plural(r.serials.length, "phone", "phones")}`;
}

export function repeatStatus(r: Repeat): string {
  if (r.running) return "Playing now.";
  if (!r.last) return "Starting now.";
  const next = r.next_in > 0 ? `Next in ${plural(Math.ceil(r.next_in), "second", "seconds")}.` : "Next any moment.";
  return [`Ran ${plural(r.runs, "time", "times")}.`, r.last.message, r.last.problem, next].filter(Boolean).join(" ");
}

/** Who a repeat started from the main phone goes to: that phone, and the ticked ones while they follow it. */
export function repeatTargets(main: string, ticked: string[], follow: boolean): string[] {
  return follow ? [main, ...ticked.filter((s) => s !== main)] : [main];
}

/** The line under Start: `count` is how many phones it will play on, `main` whether one of them is the main phone. */
export function repeatWho(count: number, main: boolean): string {
  const ticked = (n: number) => `${plural(n, "ticked phone", "ticked phones")}`;
  if (!main) return `Repeats on ${ticked(count)}.`;
  return count <= 1 ? "Repeats on this phone." : `Repeats on this phone and ${ticked(count - 1)}.`;
}
