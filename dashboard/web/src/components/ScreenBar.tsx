import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";

const HIDE_AFTER_MS = 3000;

/** The controls strip of the full-screen layout. On the Wall it floats over the top of the page and slides away after
 * 3 seconds without pointer movement, and comes back when the pointer moves, when something in it has keyboard focus
 * (shown by the keyboard, not left behind by a mouse click), or when the pointer is over it.
 *
 * With `solid` (the Focus cockpit) it is a row of its own at the top of the page that never moves: the phone is
 * under it, not behind it, so nothing it shows is ever covered. `identity` is what the bar says about the open phone,
 * at its left edge; the children are the buttons, at its right. */
export default function ScreenBar({ children, solid = false, identity }: { children: ReactNode; solid?: boolean; identity?: ReactNode }) {
  if (solid)
    return (
      <div role="toolbar" aria-label="Screen controls" data-shown="true" data-solid="true" className="mb-2 flex h-12 items-center justify-between gap-3 overflow-hidden rounded-lg border border-line bg-panel px-3">
        <div className="flex min-w-0 items-center gap-3 overflow-hidden">{identity}</div>
        <div className="flex shrink-0 items-center gap-3">{children}</div>
      </div>
    );
  return <FloatingBar>{children}</FloatingBar>;
}

function FloatingBar({ children }: { children: ReactNode }) {
  const [shown, setShown] = useState(true);
  const timer = useRef<number | undefined>(undefined);
  const over = useRef(false);

  const wake = useCallback(() => {
    setShown(true);
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => {
      if (!over.current) setShown(false);
    }, HIDE_AFTER_MS);
  }, []);

  useEffect(() => {
    wake();
    window.addEventListener("pointermove", wake);
    window.addEventListener("pointerdown", wake);
    return () => {
      window.removeEventListener("pointermove", wake);
      window.removeEventListener("pointerdown", wake);
      window.clearTimeout(timer.current);
    };
  }, [wake]);

  return (
    <div
      role="toolbar"
      aria-label="Screen controls"
      data-shown={shown ? "true" : "false"}
      onPointerEnter={() => {
        over.current = true;
        setShown(true);
      }}
      onPointerLeave={() => {
        over.current = false;
        wake();
      }}
      className={`fixed inset-x-0 top-0 z-40 flex flex-wrap items-center justify-end gap-3 border-b border-line bg-panel/95 px-3 py-2 shadow-md backdrop-blur transition-transform duration-200 has-[:focus-visible]:translate-y-0 motion-reduce:transition-none ${shown ? "translate-y-0" : "-translate-y-full"}`}
    >
      {children}
    </div>
  );
}
