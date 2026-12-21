import { useEffect, useRef, useState } from "react";
import { api, type ActionResult } from "../api";
import { gestureTarget } from "../gestures";
import { repeatWho } from "../repeats";
import GestureButtons from "./GestureButtons";
import RepeatPanel, { useRepeats } from "./RepeatPanel";
import { useAction } from "./ui";

/** The Wall's Gestures button: a small panel of gestures that are sent to the phones in `serials` (the ticked ones)
 * and answered with one line, like the other actions. There is no main phone here: each phone plays it on its own screen. */
export default function GestureMenu({ serials }: { serials: string[] }) {
  const [open, setOpen] = useState(false);
  const { busy, run } = useAction();
  const box = useRef<HTMLDivElement>(null);
  const { repeats, reload } = useRepeats();

  useEffect(() => {
    if (!open) return;
    const key = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    const away = (e: PointerEvent) => box.current && !box.current.contains(e.target as Node) && setOpen(false);
    window.addEventListener("keydown", key);
    window.addEventListener("pointerdown", away);
    return () => {
      window.removeEventListener("keydown", key);
      window.removeEventListener("pointerdown", away);
    };
  }, [open]);

  const send = (gesture: string) =>
    run(gesture, () => api<{ results: ActionResult[]; message: string }>("/api/phones/gesture", { body: { gesture, serials } }), (r) => {
        const left = r.results.find((x) => !x.ok);
        return left ? `${r.message} ${left.message}` : r.message;
      });

  return (
    <div ref={box} className="relative">
      <button className="btn" aria-expanded={open} aria-haspopup="true" onClick={() => setOpen((o) => !o)} title="Send a swipe, tap or pinch to the ticked phones">
        Gestures{repeats.length > 0 ? ` (${repeats.length} repeating)` : ""}
      </button>
      {open && (
        <div role="dialog" aria-label="Gestures" className="absolute right-0 top-full z-50 mt-2 w-[19rem] rounded-lg border border-line bg-panel p-3 shadow-xl">
          <p role="status" className="mb-2 text-[0.9rem] text-muted">
            {gestureTarget(serials.length)}
          </p>
          <GestureButtons onGesture={send} disabled={serials.length === 0} busy={!!busy} />
          <hr className="my-3 border-line" />
          <RepeatPanel serials={serials} who={repeatWho(serials.length, false)} repeats={repeats} reload={reload} />
        </div>
      )}
    </div>
  );
}
