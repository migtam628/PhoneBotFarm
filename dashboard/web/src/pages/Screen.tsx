import { useCallback, useEffect, useRef, useState } from "react";
import { api, phoneName, usePoll, type PhonesData } from "../api";
import { navigate } from "../App";
import {
  Battery,
  Dot,
  PageHead,
  Tape,
  Temp,
  stateColor,
  useToast,
} from "../components/ui";
import { clamp01, containedRect, onPicture, toFraction } from "../screenMath";

const SPEEDS = [
  { ms: 300, label: "Fast" },
  { ms: 900, label: "Normal" },
  { ms: 2500, label: "Slow" },
];
const KEYS: { key: string; label: string }[] = [
  { key: "back", label: "Back" },
  { key: "home", label: "Home" },
  { key: "recents", label: "Recent apps" },
];
const SIDE_KEYS: { key: string; label: string }[] = [
  { key: "power", label: "Power" },
  { key: "volume_up", label: "Volume up" },
  { key: "volume_down", label: "Volume down" },
  { key: "wake", label: "Wake" },
];

/** Live view: a screenshot loop. Click to tap, drag to swipe, type to send text. */
function LiveScreen({ serial }: { serial: string }) {
  const toast = useToast();
  const [speed, setSpeed] = useState(900);
  const [paused, setPaused] = useState(false);
  const [src, setSrc] = useState("");
  const [fps, setFps] = useState<number | null>(null);
  const [err, setErr] = useState("");
  const [text, setText] = useState("");
  const [shape, setShape] = useState<{ w: number; h: number } | null>(null);
  const img = useRef<HTMLImageElement>(null);
  const down = useRef<{ x: number; y: number; t: number } | null>(null);
  const lastUrl = useRef("");
  const timer = useRef<number | undefined>(undefined);
  const nudge = useRef<() => void>(() => {});

  useEffect(() => {
    let stop = false;
    let frames = 0;
    const started = Date.now();
    const loop = async () => {
      if (stop) return;
      if (paused || document.hidden) {
        timer.current = window.setTimeout(loop, 500);
        return;
      }
      try {
        const res = await fetch(
          `/api/phones/${encodeURIComponent(serial)}/screen.jpg?w=540&q=70`,
          { credentials: "same-origin" },
        );
        if (!res.ok)
          throw new Error(
            (await res.json().catch(() => ({}))).detail ??
              `Error ${res.status}`,
          );
        const url = URL.createObjectURL(await res.blob());
        if (lastUrl.current) URL.revokeObjectURL(lastUrl.current);
        lastUrl.current = url;
        if (!stop) {
          setSrc(url);
          setErr("");
          frames++;
          setFps(frames / Math.max(1, (Date.now() - started) / 1000));
        }
      } catch (e) {
        if (!stop) setErr((e as Error).message);
      }
      if (!stop) timer.current = window.setTimeout(loop, speed);
    };
    nudge.current = () => {
      window.clearTimeout(timer.current);
      timer.current = window.setTimeout(loop, 150);
    };
    loop();
    return () => {
      stop = true;
      window.clearTimeout(timer.current);
    };
  }, [serial, speed, paused]);

  const send = useCallback(
    async (body: Record<string, unknown>) => {
      try {
        await api(`/api/phones/${encodeURIComponent(serial)}/input`, { body });
        nudge.current();
      } catch (e) {
        toast((e as Error).message, "error");
      }
    },
    [serial, toast],
  );

  // Measure against the picture itself: it can be letterboxed inside the frame.
  const picture = () => {
    const el = img.current!;
    return containedRect(
      el.getBoundingClientRect(),
      el.naturalWidth,
      el.naturalHeight,
    );
  };
  const frac = (e: React.PointerEvent) =>
    toFraction(picture(), e.clientX, e.clientY);
  const landscape = shape ? shape.w > shape.h : false;

  return (
    <div className="flex flex-col gap-6 lg:flex-row lg:items-start">
      <div
        className={`mx-auto w-full shrink-0 ${landscape ? "max-w-[44rem]" : "max-w-[24rem]"}`}
      >
        <div className="rounded-[2rem] border-[4px] border-ink bg-ink p-2.5 shadow-xl">
          <div
            className="relative overflow-hidden rounded-[1.4rem] bg-[#26354b]"
            style={{
              aspectRatio: shape ? `${shape.w} / ${shape.h}` : "9 / 19.5",
            }}
          >
            {src && (
              <img
                ref={img}
                src={src}
                alt="Phone screen. Click to tap, drag to swipe."
                draggable={false}
                className="size-full cursor-crosshair touch-none object-contain select-none"
                onLoad={(e) => {
                  const { naturalWidth: w, naturalHeight: h } = e.currentTarget;
                  if (w && h)
                    setShape((s) =>
                      s && s.w === w && s.h === h ? s : { w, h },
                    );
                }}
                onPointerDown={(e) => {
                  const f = frac(e);
                  if (!onPicture(f)) return; // a click on the black bars around the picture
                  down.current = { ...f, t: Date.now() };
                  (e.target as HTMLElement).setPointerCapture(e.pointerId);
                }}
                onPointerUp={(e) => {
                  const a = down.current;
                  down.current = null;
                  if (!a) return;
                  const b = clamp01(frac(e));
                  const pic = picture();
                  const dist = Math.hypot(
                    (b.x - a.x) * pic.width,
                    (b.y - a.y) * pic.height,
                  );
                  if (dist < 8)
                    send({ kind: "tap", x: a.x, y: a.y, landscape });
                  else
                    send({
                      kind: "swipe",
                      x: a.x,
                      y: a.y,
                      x2: b.x,
                      y2: b.y,
                      landscape,
                      ms: Math.min(1500, Math.max(120, Date.now() - a.t)),
                    });
                }}
              />
            )}
            {!src && !err && (
              <div className="absolute inset-0 flex items-center justify-center text-white/70">
                Connecting
              </div>
            )}
            {err && (
              <div className="absolute inset-x-3 bottom-3 rounded-md bg-hot px-3 py-2 text-[0.9rem] text-white">
                {err}
              </div>
            )}
          </div>
        </div>
        <div className="mt-3 grid grid-cols-3 gap-2">
          {KEYS.map((k) => (
            <button
              key={k.key}
              className="btn"
              onClick={() => send({ kind: "key", key: k.key })}
            >
              {k.label}
            </button>
          ))}
        </div>
      </div>

      <div className="grid flex-1 gap-5">
        <div className="rounded-lg border border-line bg-panel p-4">
          <h2 className="mb-2 font-semibold">Type on the phone</h2>
          <form
            className="flex gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              if (!text) return;
              send({ kind: "text", text });
              setText("");
            }}
          >
            <input
              className="field"
              value={text}
              onChange={(e) => setText(e.target.value)}
              placeholder="Tap a text box on the phone first"
            />
            <button className="btn primary">Send</button>
          </form>
          <div className="mt-2 flex gap-2">
            <button
              className="btn small"
              onClick={() => send({ kind: "key", key: "enter" })}
            >
              Enter
            </button>
            <button
              className="btn small"
              onClick={() => send({ kind: "key", key: "delete" })}
            >
              Delete
            </button>
          </div>
        </div>
        <div className="rounded-lg border border-line bg-panel p-4">
          <h2 className="mb-2 font-semibold">Buttons</h2>
          <div className="flex flex-wrap gap-2">
            {SIDE_KEYS.map((k) => (
              <button
                key={k.key}
                className="btn"
                onClick={() => send({ kind: "key", key: k.key })}
              >
                {k.label}
              </button>
            ))}
          </div>
        </div>
        <div className="rounded-lg border border-line bg-panel p-4">
          <h2 className="mb-2 font-semibold">Picture updates</h2>
          <div className="flex flex-wrap items-center gap-2">
            {SPEEDS.map((s) => (
              <button
                key={s.ms}
                className={`btn small ${speed === s.ms && !paused ? "primary" : ""}`}
                onClick={() => (setSpeed(s.ms), setPaused(false))}
              >
                {s.label}
              </button>
            ))}
            <button
              className={`btn small ${paused ? "primary" : ""}`}
              onClick={() => setPaused((p) => !p)}
            >
              {paused ? "Paused" : "Pause"}
            </button>
            {fps != null && (
              <span className="text-[0.9rem] text-muted">
                about {fps.toFixed(1)} pictures a second
              </span>
            )}
          </div>
          <p className="mt-3 max-w-[60ch] text-[0.9rem] text-muted">
            This view sends screenshots over the network, so it's for checks and
            quick fixes. For smooth, full-speed control from your Mac, use{" "}
            <code className="rounded bg-white px-1 text-ink">pf-view</code>{" "}
            (guide section 8).
          </p>
        </div>
      </div>
    </div>
  );
}

export default function ScreenPage({ serial }: { serial: string }) {
  const { data } = usePoll<PhonesData>("/api/phones", 5000);
  const phones = data?.phones ?? [];
  const current = phones.find((p) => p.serial === serial);
  const ready = phones.filter((p) => p.state === "device");

  useEffect(() => {
    if (!serial && ready.length)
      navigate(`/screen/${encodeURIComponent(ready[0].serial)}`);
  }, [serial, ready]);

  return (
    <div>
      <PageHead title={current ? `${phoneName(current)} screen` : "Screen"}>
        {current && (
          <span className="flex items-center gap-3 text-[0.95rem]">
            <Battery level={current.battery} />
            <Temp value={current.temp} level={current.temp_level} />
            <span className="text-muted">{current.model}</span>
          </span>
        )}
      </PageHead>
      <nav
        className="-mx-1 mb-5 flex gap-2 overflow-x-auto px-1 pb-1"
        aria-label="Choose a phone"
      >
        {phones.map((p) => (
          <button
            key={p.serial}
            disabled={p.state !== "device"}
            onClick={() => navigate(`/screen/${encodeURIComponent(p.serial)}`)}
            className={`flex shrink-0 items-center gap-2 rounded-md border-2 px-2 py-1.5 disabled:opacity-40 ${p.serial === serial ? "border-cobalt bg-white" : "border-transparent hover:border-line"}`}
            aria-current={p.serial === serial ? "true" : undefined}
          >
            <Dot color={stateColor(p)} className="size-2" />
            <Tape phone={p} size="sm" />
          </button>
        ))}
      </nav>
      {current?.state === "device" ? (
        <LiveScreen key={serial} serial={serial} />
      ) : (
        <p className="rounded-lg border border-dashed border-line bg-panel p-6 text-muted">
          {data && !ready.length
            ? "No phones are ready yet."
            : current
              ? `${phoneName(current)} isn't ready: ${current.hint}`
              : "Pick a phone above."}
        </p>
      )}
    </div>
  );
}
