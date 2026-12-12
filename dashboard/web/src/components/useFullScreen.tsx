import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { isFullScreenLayout, type FullScreenEnv } from "../fullScreen";

export interface FullScreenState {
  /** Use the full-screen layout (no sidebar, bars that hide) on the Screen pages. */
  on: boolean;
  toggle: () => void;
}

const Ctx = createContext<FullScreenState>({ on: false, toggle: () => {} });
export const FullScreenProvider = Ctx.Provider;
export function useFullScreenState(): FullScreenState {
  return useContext(Ctx);
}

function readEnv(): FullScreenEnv {
  let displayModeFullscreen = false;
  try {
    displayModeFullscreen = window.matchMedia("(display-mode: fullscreen)").matches;
  } catch {
    /* no matchMedia: leave it false */
  }
  return {
    fullscreenElement: !!document.fullscreenElement,
    displayModeFullscreen,
    innerWidth: window.innerWidth,
    innerHeight: window.innerHeight,
    screenWidth: window.screen.width,
    screenHeight: window.screen.height,
    manual: false,
  };
}

/** Is the window full screen (by the browser's own fullscreen, an app window, or just filling the screen)? The
 * toggle overrides that either way: on turns the layout on and asks the browser for real full screen where it is
 * allowed; off turns it off even in a full window (so the sidebar can come back). The override clears when the
 * window's own state changes, so leaving full screen with Esc always returns to the normal layout. */
export function useFullScreen(): FullScreenState {
  const [override, setOverride] = useState<"on" | "off" | null>(null);
  const [detected, setDetected] = useState(() => isFullScreenLayout(readEnv()));

  useEffect(() => {
    const look = () => setDetected(isFullScreenLayout(readEnv()));
    look();
    window.addEventListener("resize", look);
    document.addEventListener("fullscreenchange", look);
    return () => {
      window.removeEventListener("resize", look);
      document.removeEventListener("fullscreenchange", look);
    };
  }, []);
  useEffect(() => setOverride(null), [detected]);

  const on = override === "on" ? true : override === "off" ? false : detected;
  const toggle = useCallback(() => {
    if (on) {
      setOverride(detected ? "off" : null);
      if (document.fullscreenElement) document.exitFullscreen?.().catch(() => {});
    } else {
      setOverride("on");
      // Needs a click or key press, which this is; some windows (a desktop app's) do not allow it, and the layout
      // is on regardless.
      document.documentElement.requestFullscreen?.().catch(() => {});
    }
  }, [on, detected]);
  return { on, toggle };
}
