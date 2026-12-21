import { GESTURES } from "../gestures";

/** The gesture buttons, in a grid. `onGesture` gets the gesture's key. While `busy` (one is being played) they wait. */
export default function GestureButtons({ onGesture, disabled = false, busy = false, columns = "grid-cols-2" }: { onGesture: (key: string) => void; disabled?: boolean; busy?: boolean; columns?: string }) {
  return (
    <div role="group" aria-label="Gestures" className={`grid ${columns} gap-1.5`}>
      {GESTURES.map((g) => (
        <button key={g.key} type="button" className="btn small px-1" title={g.hint} disabled={disabled || busy} onClick={() => onGesture(g.key)}>
          {g.label}
        </button>
      ))}
    </div>
  );
}
