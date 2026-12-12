import { useEffect, useRef } from "react";
import { matchShortcut, type Shortcut } from "../fullScreen";

/** Ctrl+Alt shortcuts for the Screen pages. They are caught on the way down (the capture phase), before the key
 * reaches the phone's keyboard handler, so a shortcut never types into the phone. */
export function useScreenShortcuts(handlers: Partial<Record<Shortcut, () => void>>) {
  const latest = useRef(handlers);
  latest.current = handlers;
  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      const which = matchShortcut({
        ctrlKey: e.ctrlKey,
        altKey: e.altKey,
        metaKey: e.metaKey,
        altGraph: e.getModifierState?.("AltGraph") ?? false,
        code: e.code,
      });
      if (!which) return;
      e.preventDefault();
      e.stopPropagation();
      e.stopImmediatePropagation();
      if (!e.repeat) latest.current[which]?.();
    };
    window.addEventListener("keydown", on, true);
    return () => window.removeEventListener("keydown", on, true);
  }, []);
}
