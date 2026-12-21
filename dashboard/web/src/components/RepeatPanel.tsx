import { useState } from "react";
import { api, usePoll } from "../api";
import { GESTURES } from "../gestures";
import { DEFAULT_EVERY, everyProblem, parseEvery, repeatStatus, repeatTitle, type Repeat } from "../repeats";
import { useAction } from "./ui";

/** What the server is repeating right now, refreshed every few seconds, and a way to change that. */
export function useRepeats(ms = 3000) {
  const { data, reload } = usePoll<{ repeats: Repeat[] }>("/api/repeats", ms);
  return { repeats: data?.repeats ?? [], reload };
}

/** Start a gesture repeating on `serials` every N seconds, and see and stop the ones that are running.
 * The server keeps them going with this page closed; stopping the dashboard stops them. */
export default function RepeatPanel({ serials, who, repeats, reload }: { serials: string[]; who: string; repeats: Repeat[]; reload: () => void }) {
  const [gesture, setGesture] = useState("swipe-up");
  const [every, setEvery] = useState(String(DEFAULT_EVERY));
  const { busy, run } = useAction();
  const problem = everyProblem(every);
  const canStart = serials.length > 0 && !problem && !busy;

  const start = async () => {
    const n = parseEvery(every);
    if (n === null) return;
    await run("start", () => api<{ message: string }>("/api/repeats", { body: { gesture, serials, every: n } }));
    reload();
  };
  const stop = async (id: string) => {
    await run(`stop-${id}`, () => api<{ message: string }>(`/api/repeats/${encodeURIComponent(id)}`, { method: "DELETE" }));
    reload();
  };

  return (
    <div role="group" aria-label="Repeat a gesture">
      <p className="mb-1.5 text-[0.85rem] font-medium">Repeat</p>
      <div className="flex flex-wrap items-center gap-1.5">
        <select className="field min-w-0 flex-1 py-1" aria-label="Gesture to repeat" value={gesture} onChange={(e) => setGesture(e.target.value)}>
          {GESTURES.map((g) => (
            <option key={g.key} value={g.key}>
              {g.label}
            </option>
          ))}
        </select>
        <label className="flex items-center gap-1.5 text-[0.85rem]">
          every
          <input
            className="field w-16 py-1"
            inputMode="decimal"
            aria-label="Seconds between repeats"
            aria-invalid={!!problem}
            value={every}
            onChange={(e) => setEvery(e.target.value)}
          />
          s
        </label>
      </div>
      <div className="mt-1.5 flex items-center gap-2">
        <button type="button" className="btn small primary" disabled={!canStart} onClick={start}>
          Start repeating
        </button>
        <p aria-live="polite" className="text-[0.85rem] text-muted">
          {problem || (serials.length === 0 ? "No phones to send to." : who)}
        </p>
      </div>
      {repeats.length > 0 && (
        <ul className="mt-2.5 grid gap-1.5" aria-label="Running repeats">
          {repeats.map((r) => (
            <li key={r.id} className="rounded-md border border-line p-2 text-[0.85rem]">
              <p className="font-medium">{repeatTitle(r)}</p>
              <p className="mt-0.5 text-muted">{repeatStatus(r)}</p>
              <button type="button" className="btn small mt-1.5" aria-label={`Stop ${repeatTitle(r)}`} disabled={busy === `stop-${r.id}`} onClick={() => stop(r.id)}>
                Stop
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
