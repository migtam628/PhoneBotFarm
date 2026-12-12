import type { ScreenView } from "../screenView";

const VIEWS: { view: ScreenView; label: string; hint: string }[] = [
  { view: "wall", label: "Wall", hint: "Every phone at once" },
  { view: "focus", label: "Focus", hint: "One phone, large, with controls" },
];

/** The Wall | Focus switch at the top of the Screen pages. */
export default function ViewSwitch({ view, onChange, focusDisabled = false }: { view: ScreenView; onChange: (v: ScreenView) => void; focusDisabled?: boolean }) {
  return (
    <div role="group" aria-label="Screen view" className="inline-flex rounded-md border-2 border-line bg-panel p-0.5">
      {VIEWS.map((v) => {
        const on = v.view === view;
        const disabled = v.view === "focus" && focusDisabled && !on;
        return (
          <button
            key={v.view}
            type="button"
            aria-pressed={on}
            disabled={disabled}
            title={disabled ? "No phone is ready yet" : v.hint}
            onClick={() => !on && onChange(v.view)}
            className={`rounded px-3 py-1 font-medium disabled:opacity-40 ${on ? "bg-ink text-white" : "text-muted hover:text-ink"}`}
          >
            {v.label}
          </button>
        );
      })}
    </div>
  );
}
