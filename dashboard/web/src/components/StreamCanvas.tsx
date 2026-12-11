import { useEffect, useRef, useState } from "react";
import { androidKey } from "../stream/keymap";
import { keyMsg, pasteMsg, scrollMsg, textMsg, touchMsg, type StreamEvent } from "../stream/protocol";
import { StreamPlayer, type PlayerState } from "../stream/player";
import { PointerSlots, pictureFraction } from "../stream/touch";
import { clamp01, containedRect, toFraction } from "../screenMath";

/** What a page can do with a live stream it did not create. */
export interface StreamHandle {
  send(msg: string): void;
}

export function useTabVisible(): boolean {
  const [visible, setVisible] = useState(() => !document.hidden);
  useEffect(() => {
    const on = () => setVisible(!document.hidden);
    document.addEventListener("visibilitychange", on);
    return () => document.removeEventListener("visibilitychange", on);
  }, []);
  return visible;
}

interface Props {
  serial: string;
  profile: "wall" | "focus";
  /** Pointer, wheel and keyboard go to the phone. */
  interactive?: boolean;
  /** A still picture shown until the stream is live, and again if it ends. */
  poster?: string;
  fit?: "contain" | "cover";
  /** Changing this reconnects (the wall uses it to retry a phone that has cooled down). */
  restartKey?: string | number;
  /** Tiles: no "Connecting" or "Waiting" captions, only the reason a stream has ended. */
  quiet?: boolean;
  onEvent?: (e: StreamEvent) => void;
  onState?: (s: PlayerState, detail?: string) => void;
  onStats?: (s: { fps: number; rttMs: number | null }) => void;
  onShape?: (w: number, h: number) => void;
  playerRef?: { current: StreamHandle | null };
  className?: string;
}

export default function StreamCanvas({ serial, profile, interactive, poster, fit = "contain", restartKey, quiet, onEvent, onState, onStats, onShape, playerRef, className = "" }: Props) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const wrap = useRef<HTMLDivElement>(null);
  const handle = useRef<StreamPlayer | null>(null);
  const slots = useRef(new PointerSlots());
  const down = useRef(new Map<number, number>()); // browser pointer id -> finger slot
  const [state, setState] = useState<PlayerState>("connecting");
  const [detail, setDetail] = useState("");
  const [shown, setShown] = useState(false); // a picture has been painted
  const cb = useRef({ onEvent, onState, onStats, onShape });
  cb.current = { onEvent, onState, onStats, onShape };

  useEffect(() => {
    const el = canvas.current!;
    setState("connecting");
    setDetail("");
    setShown(false);
    const scheme = location.protocol === "https:" ? "wss" : "ws";
    const p = new StreamPlayer({
      url: `${scheme}://${location.host}/api/stream/${encodeURIComponent(serial)}?profile=${profile}`,
      canvas: el,
      onState: (s, d) => {
        setState(s);
        setDetail(d ?? "");
        setShown((was) => (s === "live" ? true : s === "closed" || s === "unsupported" || s === "connecting" ? false : was));
        cb.current.onState?.(s, d);
      },
      onStats: (s) => cb.current.onStats?.(s),
      onEvent: (e) => cb.current.onEvent?.(e),
      onSize: (w, h) => cb.current.onShape?.(w, h),
    });
    handle.current = p;
    if (playerRef) playerRef.current = p;
    p.start();
    return () => {
      p.stop();
      handle.current = null;
      if (playerRef) playerRef.current = null;
      down.current.clear();
      slots.current = new PointerSlots();
    };
  }, [serial, profile, restartKey, playerRef]);

  const send = (msg: string) => handle.current?.send(msg);
  const rect = () => canvas.current!.getBoundingClientRect();
  const clamped = (clientX: number, clientY: number) => {
    const c = canvas.current!;
    return clamp01(toFraction(containedRect(rect(), c.width, c.height), clientX, clientY));
  };

  // The wheel has to be a non-passive listener to stop the page scrolling under the phone.
  useEffect(() => {
    const el = wrap.current;
    if (!interactive || !el) return;
    const on = (e: WheelEvent) => {
      const c = canvas.current!;
      const f = pictureFraction(e.clientX, e.clientY, rect(), c.width, c.height);
      if (!f) return;
      e.preventDefault();
      const unit = e.deltaMode === 1 ? 3 : e.deltaMode === 2 ? 1 : 100; // pixels, lines, pages -> notches
      const notch = (v: number) => Math.max(-1, Math.min(1, -v / unit));
      send(scrollMsg(f.x, f.y, notch(e.deltaX), notch(e.deltaY)));
    };
    el.addEventListener("wheel", on, { passive: false });
    return () => el.removeEventListener("wheel", on);
  }, [interactive]);

  const live = shown && interactive;
  const onDown = (e: React.PointerEvent) => {
    if (!live || (e.pointerType === "mouse" && e.button !== 0)) return;
    wrap.current?.focus({ preventScroll: true });
    const c = canvas.current!;
    const f = pictureFraction(e.clientX, e.clientY, rect(), c.width, c.height);
    if (!f) return; // the black bars around the picture
    const slot = slots.current.slot(e.pointerId);
    if (slot === null) return; // ten fingers are already down
    down.current.set(e.pointerId, slot);
    e.currentTarget.setPointerCapture(e.pointerId);
    send(touchMsg("down", slot, f.x, f.y));
  };
  const onMove = (e: React.PointerEvent) => {
    const slot = down.current.get(e.pointerId);
    if (slot === undefined) return;
    const f = clamped(e.clientX, e.clientY);
    send(touchMsg("move", slot, f.x, f.y));
  };
  const onUp = (e: React.PointerEvent) => {
    const slot = down.current.get(e.pointerId);
    if (slot === undefined) return;
    down.current.delete(e.pointerId);
    slots.current.release(e.pointerId);
    const f = clamped(e.clientX, e.clientY);
    send(touchMsg("up", slot, f.x, f.y));
  };

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (!live) return;
    if ((e.ctrlKey || e.metaKey) && !e.altKey && e.key.toLowerCase() === "v") {
      e.preventDefault();
      navigator.clipboard
        ?.readText()
        .then((t) => t && send(pasteMsg(t)))
        .catch(() => {});
      return;
    }
    const code = androidKey(e);
    if (code !== null) {
      e.preventDefault();
      send(keyMsg("down", code));
    } else if (e.key.length === 1 && !e.ctrlKey && !e.metaKey && !e.altKey) {
      e.preventDefault();
      send(textMsg(e.key)); // letters travel as text, so any keyboard layout types the right character
    }
  };
  const onKeyUp = (e: React.KeyboardEvent) => {
    if (!live) return;
    const code = androidKey(e);
    if (code !== null) {
      e.preventDefault();
      send(keyMsg("up", code));
    }
  };

  const caption =
    state === "closed"
      ? detail
      : state === "unsupported"
        ? quiet
          ? ""
          : detail
        : state === "waiting"
          ? quiet
            ? ""
            : detail || "Waiting for the phone…"
          : state === "connecting" && !quiet
            ? "Connecting…"
            : "";

  return (
    <div
      ref={wrap}
      tabIndex={interactive ? 0 : undefined}
      onKeyDown={onKeyDown}
      onKeyUp={onKeyUp}
      className={`relative size-full overflow-hidden outline-none ${interactive ? "focus-visible:ring-2 focus-visible:ring-cobalt" : ""} ${className}`}
    >
      {poster && !shown && <img src={poster} alt="" draggable={false} className="absolute inset-0 size-full object-cover" onError={(e) => (e.currentTarget.style.display = "none")} />}
      <canvas
        ref={canvas}
        aria-label={interactive ? "Phone screen. Click to tap, drag to swipe, type to send keys." : undefined}
        className={`absolute inset-0 size-full ${fit === "cover" ? "object-cover" : "object-contain"} ${shown ? "" : "invisible"} ${interactive ? "cursor-crosshair touch-none select-none" : ""}`}
        onPointerDown={interactive ? onDown : undefined}
        onPointerMove={interactive ? onMove : undefined}
        onPointerUp={interactive ? onUp : undefined}
        onPointerCancel={interactive ? onUp : undefined}
      />
      {caption && <div className="absolute inset-x-0 bottom-0 bg-ink/75 px-2 py-1.5 text-center text-[0.8rem] leading-snug text-white" role="status">{caption}</div>}
    </div>
  );
}
