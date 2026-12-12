/** How many tiles may stream live at once, and which ones. Pure functions: the hook that wires them to the
 * page is components/useLiveTiles.ts. The rest of the tiles show a snapshot until they are pointed at. */

export const BUDGET_START = 24;
export const BUDGET_MIN = 6;
export const GROW_BY = 4;
export const GROW_AFTER_MS = 30_000;
export const SHRINK_AFTER_MS = 15_000;

export interface BudgetState {
  budget: number;
  /** When most live tiles first fell behind, or null while they are keeping up. */
  badSince: number | null;
  /** When the live tiles first all kept up while using the whole budget, or null. */
  goodSince: number | null;
}

/** Live tiles and how many of them are running well under their expected frame rate. */
export interface Health {
  live: number;
  slow: number;
}

export function startBudget(): BudgetState {
  return { budget: BUDGET_START, badSince: null, goodSince: null };
}

/** One look at how the live tiles are doing. Falls by a quarter after 15 s of most tiles being slow; grows by 4
 * after 30 s of every tile keeping up while the whole budget is in use (more tiles than the budget cannot gain
 * from a bigger one). It never falls below 6 and never grows past the number of tiles. */
export function stepBudget(s: BudgetState, h: Health, tiles: number, nowMs: number): BudgetState {
  const behind = h.live > 0 && h.slow * 2 > h.live;
  if (behind) {
    const since = s.badSince ?? nowMs;
    if (nowMs - since >= SHRINK_AFTER_MS) {
      const drop = Math.max(1, Math.floor(s.budget / 4));
      return { budget: Math.max(BUDGET_MIN, s.budget - drop), badSince: null, goodSince: null };
    }
    return { ...s, badSince: since, goodSince: null };
  }
  const using = h.live >= s.budget && h.slow === 0 && s.budget < tiles;
  if (using) {
    const since = s.goodSince ?? nowMs;
    if (nowMs - since >= GROW_AFTER_MS) {
      return { budget: Math.min(s.budget + GROW_BY, Math.max(s.budget, tiles)), badSince: null, goodSince: null };
    }
    return { ...s, badSince: null, goodSince: since };
  }
  return { ...s, badSince: null, goodSince: null };
}

export interface TileWant {
  serial: string;
  /** Scrolled into view. */
  visible: boolean;
  /** Under the pointer or holding the keyboard. */
  pinned: boolean;
  /** Ticked for "Control all phones". */
  ticked: boolean;
  /** Live a moment ago: it keeps its place over an equal tile that is not. */
  wasLive: boolean;
  /** When the person last used it (a larger number is more recent). */
  lastUsed: number;
}

/** Which tiles stream live: only visible ones, pinned first (the one used most recently first), then ticked, then
 * the others in order; a tile that was live wins ties. At most `budget`. */
export function chooseLive(tiles: TileWant[], budget: number): Set<string> {
  const rank = (t: TileWant) => (t.pinned ? 0 : t.ticked ? 1 : 2);
  const order = tiles
    .map((t, i) => ({ t, i }))
    .filter(({ t }) => t.visible)
    .sort((a, b) => {
      const ra = rank(a.t);
      const rb = rank(b.t);
      if (ra !== rb) return ra - rb;
      if (ra === 0 && a.t.lastUsed !== b.t.lastUsed) return b.t.lastUsed - a.t.lastUsed;
      if (a.t.wasLive !== b.t.wasLive) return a.t.wasLive ? -1 : 1;
      return a.i - b.i;
    });
  return new Set(order.slice(0, Math.max(0, budget)).map(({ t }) => t.serial));
}

/** Seconds between snapshot refreshes: 30, or about half a second per phone on a big wall, so the host's capture
 * queue (3 at a time) is never asked for more than it can do. */
export function snapshotEverySeconds(tiles: number): number {
  return Math.max(30, Math.ceil(tiles * 0.5));
}

/** A compatibility-engine buffer longer than this means the browser is running late. */
export const BEHIND_BUFFER_MS = 500;

/** Is this live tile falling behind? Only when the player dropped pictures because the decoder was backed up, or the
 * compatibility buffer has grown. A low picture rate alone is not it: a phone showing a still screen sends few. */
export function isBehind(s: { dropped: number; bufferMs: number | null }): boolean {
  return s.dropped > 0 || (s.bufferMs ?? 0) > BEHIND_BUFFER_MS;
}

/** What the person typed for "live tiles at once": a whole number from 1 to 500, or null for Auto. */
export function parseBudgetSetting(raw: string | null): number | null {
  if (raw == null) return null;
  const n = Math.floor(Number(raw.trim()));
  if (!Number.isFinite(n) || n < 1) return null;
  return Math.min(500, n);
}
