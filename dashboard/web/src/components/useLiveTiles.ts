import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  chooseLive,
  parseBudgetSetting,
  snapshotEverySeconds,
  startBudget,
  stepBudget,
  type BudgetState,
  type TileWant,
} from "../liveBudget";

export const BUDGET_KEY = "pf-live-budget";
/** The tile's expected frame rate on the wall (the server's wall profile is 10 fps); under 60% of it is slow. */
const SLOW_FPS = 6;
const LOOK_EVERY_MS = 2000;
const FRESH_MS = 6000;
/** Pointing at a tile for this long asks for it to be live, so sweeping across a wall does not start every tile. */
const PIN_DELAY_MS = 250;

/** The person's choice for how many tiles may be live: a number, or null for Auto. Kept in this browser. */
export function readBudgetSetting(): number | null {
  try {
    return parseBudgetSetting(localStorage.getItem(BUDGET_KEY));
  } catch {
    return null;
  }
}
export function writeBudgetSetting(n: number | null) {
  try {
    if (n == null) localStorage.removeItem(BUDGET_KEY);
    else localStorage.setItem(BUDGET_KEY, String(n));
  } catch {
    /* storage can be unavailable; the choice then lasts until the page closes */
  }
}

export interface LiveTiles {
  /** The phones whose tiles stream live right now. Every other tile shows a snapshot. */
  live: Set<string>;
  /** How many tiles may be live at once. */
  budget: number;
  /** True when the person fixed the number in Settings. */
  fixed: boolean;
  /** Pass to a tile's `ref`: tells the hook whether the tile is on screen. */
  tileRef: (serial: string) => (el: Element | null) => void;
  /** Pointing at (or focusing) a tile asks for it to be live. */
  pin: (serial: string, on: boolean) => void;
  /** A live tile's frame rate (from StreamCanvas's onStats); slow tiles make the budget shrink. */
  report: (serial: string, fps: number) => void;
  /** Changes every `snapshotSeconds`, staggered by tile, so snapshots never refresh all at once. */
  stampFor: (serial: string) => number;
  snapshotSeconds: number;
  /** Ask every snapshot to reload now (after a screenshot action). */
  refreshSnapshots: () => void;
}

/** Decides which of a grid of tiles stream live. Used by every grid: the Phones page, the Wall and the "Control all"
 * strip. Only tiles that are scrolled into view can be live, and no more than the budget, which starts small and
 * follows how smooth the live tiles are. */
export function useLiveTiles(serials: string[], opts: { enabled: boolean; ticked?: Set<string> }): LiveTiles {
  const { enabled, ticked } = opts;
  const listKey = serials.join("|");
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const list = useMemo(() => serials, [listKey]);
  const tickedKey = ticked ? [...ticked].sort().join("|") : "";
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const tickedSet = useMemo(() => ticked ?? new Set<string>(), [tickedKey]);
  const [visible, setVisible] = useState<Set<string>>(new Set());
  const [pinned, setPinned] = useState<Map<string, number>>(new Map());
  const [setting] = useState(readBudgetSetting);
  const [state, setState] = useState<BudgetState>(startBudget);
  const [now, setNow] = useState(() => Date.now());
  const [bump, setBump] = useState(0);
  const reports = useRef(new Map<string, { fps: number; at: number }>());
  const was = useRef<Set<string>>(new Set());
  const used = useRef(new Map<string, number>());
  const observer = useRef<IntersectionObserver | null>(null);
  const els = useRef(new Map<string, Element>());

  useEffect(() => {
    const io = new IntersectionObserver(
      (entries) => {
        setVisible((cur) => {
          const next = new Set(cur);
          for (const e of entries) {
            const serial = (e.target as HTMLElement).dataset.liveSerial;
            if (!serial) continue;
            if (e.isIntersecting) next.add(serial);
            else next.delete(serial);
          }
          return next.size === cur.size && [...next].every((s) => cur.has(s)) ? cur : next;
        });
      },
      { rootMargin: "120px" },
    );
    observer.current = io;
    els.current.forEach((el) => io.observe(el));
    return () => io.disconnect();
  }, []);

  const tileRef = useCallback(
    (serial: string) => (el: Element | null) => {
      const old = els.current.get(serial);
      if (old && old !== el) observer.current?.unobserve(old);
      if (!el) {
        els.current.delete(serial);
        return;
      }
      (el as HTMLElement).dataset.liveSerial = serial;
      els.current.set(serial, el);
      observer.current?.observe(el);
    },
    [],
  );

  const timers = useRef(new Map<string, number>());
  useEffect(() => {
    const t = timers.current;
    return () => t.forEach((id) => window.clearTimeout(id));
  }, []);
  const pin = useCallback((serial: string, on: boolean) => {
    const waiting = timers.current.get(serial);
    if (waiting !== undefined) {
      window.clearTimeout(waiting);
      timers.current.delete(serial);
    }
    if (on) {
      timers.current.set(
        serial,
        window.setTimeout(() => {
          timers.current.delete(serial);
          const t = Date.now();
          used.current.set(serial, t);
          setPinned((cur) => (cur.has(serial) ? cur : new Map(cur).set(serial, t)));
        }, PIN_DELAY_MS),
      );
    } else {
      setPinned((cur) => {
        if (!cur.has(serial)) return cur;
        const next = new Map(cur);
        next.delete(serial);
        return next;
      });
    }
  }, []);

  const report = useCallback((serial: string, fps: number) => {
    reports.current.set(serial, { fps, at: Date.now() });
  }, []);

  const budget = setting ?? state.budget;
  const live = useMemo(() => {
    if (!enabled) return new Set<string>();
    const tiles: TileWant[] = list.map((serial) => ({
      serial,
      visible: visible.has(serial),
      pinned: pinned.has(serial),
      ticked: tickedSet.has(serial),
      wasLive: was.current.has(serial),
      lastUsed: pinned.get(serial) ?? used.current.get(serial) ?? 0,
    }));
    return chooseLive(tiles, budget);
  }, [enabled, list, visible, pinned, tickedSet, budget]);
  useEffect(() => {
    was.current = live;
  }, [live]);

  // Every couple of seconds: how are the live tiles doing, and a fresh clock for the snapshots.
  useEffect(() => {
    const id = window.setInterval(() => {
      const t = Date.now();
      setNow(t);
      if (setting != null || !enabled) return;
      let n = 0;
      let slow = 0;
      for (const serial of was.current) {
        const r = reports.current.get(serial);
        if (!r || t - r.at > FRESH_MS) continue;
        n++;
        if (r.fps < SLOW_FPS) slow++;
      }
      setState((s) => {
        const next = stepBudget(s, { live: n, slow }, list.length, t);
        return next.budget === s.budget && next.badSince === s.badSince && next.goodSince === s.goodSince ? s : next;
      });
    }, LOOK_EVERY_MS);
    return () => window.clearInterval(id);
  }, [setting, enabled, list.length]);

  const snapshotSeconds = snapshotEverySeconds(list.length);
  const index = useMemo(() => new Map(list.map((s, i) => [s, i])), [list]);
  const stampFor = useCallback(
    (serial: string) => {
      const every = snapshotSeconds * 1000;
      const offset = list.length ? ((index.get(serial) ?? 0) / list.length) * every : 0;
      return Math.floor((now + offset) / every) + bump * 1_000_000;
    },
    [now, bump, snapshotSeconds, list.length, index],
  );

  const refreshSnapshots = useCallback(() => setBump((b) => b + 1), []);

  return { live, budget, fixed: setting != null, tileRef, pin, report, stampFor, snapshotSeconds, refreshSnapshots };
}
