import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, phoneName, usePoll, type Phone, type PhonesData } from "../api";
import { navigate } from "../App";
import DiagnosticsButton from "../components/DiagnosticsButton";
import { useLiveTiles, type LiveTiles } from "../components/useLiveTiles";
import StreamCanvas, { useTabVisible, type StreamHandle } from "../components/StreamCanvas";
import { asSentence, browserEnv, describeVideo, RECONNECTING, streamSupport, type PlayerState, type StreamStats } from "../stream/player";
import { gestureMsg, keyMsg, pasteMsg, syncMsg, textMsg, wakeMsg, type SkipReason, type StreamEvent } from "../stream/protocol";
import { skipReasonText, syncSummary } from "../stream/sync";
import { readUnticked, saveUnticked, tickAllOf, tickNoneOf } from "../syncTicks";
import { canStream } from "../streamable";
import { othersIn, reconcileSlots, type Slots } from "../slotOrder";
import CockpitRail from "../components/CockpitRail";
import GestureButtons from "../components/GestureButtons";
import RepeatPanel, { useRepeats } from "../components/RepeatPanel";
import { repeatTargets, repeatWho } from "../repeats";
import { gestureTarget } from "../gestures";
import CockpitWall from "../components/CockpitWall";
import ViewSwitch from "../components/ViewSwitch";
import { neighbor, writeLast, writeView } from "../screenView";
import ScreenBar from "../components/ScreenBar";
import { useFullScreenState } from "../components/useFullScreen";
import { cockpitPhoneWidth, toolsOpenByDefault } from "../fullScreen";
import { useScreenShortcuts } from "../components/useScreenShortcuts";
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

/** The fallback view: a screenshot loop. Click to tap, drag to swipe, type to send text. */
function ShotScreen({ serial }: { serial: string }) {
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


// Android key codes for the buttons beside the screen.
const KEYCODE: Record<string, number> = { back: 4, home: 3, recents: 187, power: 26, volume_up: 24, volume_down: 25 };
function StripTile({ phone, ticked, onTick, skip, tiles, enabled }: { phone: Phone; ticked: boolean; onTick: (v: boolean) => void; skip?: string; tiles: LiveTiles; enabled: boolean }) {
  const live = tiles.live.has(phone.serial);
  const thumb = `/api/phones/${encodeURIComponent(phone.serial)}/thumb.jpg?max_age=${Math.max(5, tiles.snapshotSeconds - 5)}&t=${tiles.stampFor(phone.serial)}`;
  return (
    <div className="flex flex-col items-center">
      <div
        ref={tiles.tileRef(phone.serial)}
        onPointerEnter={() => enabled && tiles.pin(phone.serial, true)}
        onPointerLeave={() => tiles.pin(phone.serial, false)}
        className={`relative w-full max-w-[5.5rem] rounded-xl border-[3px] bg-ink p-1 ${ticked && enabled ? "border-cobalt" : "border-ink"}`}
      >
        <div className="relative aspect-[9/19.5] overflow-hidden rounded-lg bg-[#26354b]">
          <button className="block size-full" onClick={() => navigate(`/screen/${encodeURIComponent(phone.serial)}`)} title={`Open ${phoneName(phone)}'s screen`}>
            {live ? <StreamCanvas serial={phone.serial} profile="wall" quiet fit="cover" restartKey={phone.temp_level} poster={thumb} onStats={(st) => tiles.report(phone.serial, st)} /> : <img src={thumb} alt="" loading="lazy" className="size-full object-cover" />}
          </button>
          {skip && <span className="absolute inset-x-0 bottom-0 bg-hot/90 px-1 py-0.5 text-center text-[0.7rem] leading-tight font-semibold text-white">{skipReasonText(skip)}</span>}
        </div>
        <label className="absolute -top-2 -left-2 flex size-6 cursor-pointer items-center justify-center rounded-full border-2 border-line bg-white" title={ticked ? "Included when controlling all phones" : "Left out when controlling all phones"}>
          <input type="checkbox" className="size-3.5 accent-[var(--color-cobalt)]" checked={ticked} onChange={(e) => onTick(e.target.checked)} aria-label={`Control ${phoneName(phone)} too`} />
        </label>
      </div>
      <div className="mt-1.5 max-w-full overflow-hidden">
        <Tape phone={phone} size="sm" />
      </div>
    </div>
  );
}

/** Live view: video from the phone over a WebSocket, input straight back. */
/** The full-screen layout's phone chooser: a vertical strip of snapshots down the left edge. */
function Filmstrip({ phones, serial }: { phones: Phone[]; serial: string }) {
  const [stamp, setStamp] = useState(() => Math.floor(Date.now() / 30000));
  const here = useRef<HTMLButtonElement | null>(null);
  // With many phones the one that is open can be far down the strip: bring it to the middle when the strip appears.
  useEffect(() => {
    here.current?.scrollIntoView({ block: "center" });
  }, []);
  useEffect(() => {
    const t = window.setInterval(() => !document.hidden && setStamp(Math.floor(Date.now() / 30000)), 10000);
    return () => window.clearInterval(t);
  }, []);
  return (
    <nav aria-label="Choose a phone" className="flex w-[5.5rem] shrink-0 flex-col gap-2 overflow-y-auto pr-1">
      {phones.map((p) => {
        const ready = p.state === "device";
        const current = p.serial === serial;
        return (
          <button
            key={p.serial}
            ref={current ? here : undefined}
            disabled={!ready}
            aria-current={current ? "true" : undefined}
            aria-label={`Open ${phoneName(p)}`}
            title={ready ? phoneName(p) : `${phoneName(p)}: ${p.hint}`}
            onClick={() => navigate(`/screen/${encodeURIComponent(p.serial)}`)}
            className={`shrink-0 rounded-lg border-2 bg-ink p-0.5 disabled:opacity-40 ${current ? "border-cobalt" : "border-ink hover:border-line"}`}
          >
            <span className="relative block aspect-[9/19.5] overflow-hidden rounded-md bg-[#26354b]">
              {ready && <img src={`/api/phones/${encodeURIComponent(p.serial)}/thumb.jpg?max_age=25&t=${stamp}`} alt="" loading="lazy" className="size-full object-cover" />}
              <span className="absolute inset-x-0 bottom-0 truncate bg-gradient-to-t from-black/80 to-transparent px-1 pt-3 pb-0.5 text-left text-[0.7rem] leading-tight font-semibold text-white">{phoneName(p)}</span>
            </span>
          </button>
        );
      })}
    </nav>
  );
}

function FocusView({ serial, phones, current, toolsOpen, slots }: { serial: string; phones: Phone[]; current: Phone; toolsOpen: boolean; slots: Slots }) {
  const fs = useFullScreenState();
  const player = useRef<StreamHandle | null>(null);
  const everLive = useRef(false);
  const visible = useTabVisible();
  const [fallback, setFallback] = useState("");
  const [problem, setProblem] = useState("");
  const [shape, setShape] = useState<{ w: number; h: number } | null>(null);
  const [stats, setStats] = useState<StreamStats | null>(null);
  const [text, setText] = useState("");

  // Sync control: off on every visit. The ticks outlast the visit (per tab); the switch does not.
  const [syncOn, setSyncOn] = useState(false);
  const [unticked, setUnticked] = useState<Set<string>>(readUnticked);
  const [report, setReport] = useState<{ active: string[]; skipped: SkipReason[] } | null>(null);
  const others = phones.filter((p) => p.state === "device" && p.serial !== serial);
  const ticked = others.filter((p) => !unticked.has(p.serial)).map((p) => p.serial);
  const repeating = useRepeats();
  const otherSerials = others.map((p) => p.serial);
  const tickedSet = new Set(ticked);
  // Full screen: every other phone is on show beside this one, in the slots the page keeps for them, and live; the
  // normal layout shows them (as small tiles) only while "Control all phones" is on.
  const support = useMemo(() => streamSupport(browserEnv()), []);
  const byName = new Map(phones.map((p) => [p.serial, p]));
  const shown = fs.on ? othersIn(slots, phones.map((p) => p.serial)).flatMap((s) => byName.get(s) ?? []) : [];
  const tiles = useLiveTiles(fs.on ? shown.filter(canStream).map((p) => p.serial) : otherSerials, {
    enabled: fs.on ? support.ok && visible : syncOn && visible,
    ticked: tickedSet,
  });
  const wanted = useRef<string[]>([]);
  wanted.current = syncOn ? ticked : [];
  const told = useRef(false); // has the server been given a list this connection

  useEffect(() => {
    if (!syncOn && !told.current) return;
    told.current = syncOn;
    player.current?.send(syncMsg(syncOn ? ticked : []));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [syncOn, ticked.join(",")]);

  const onEvent = (e: StreamEvent) => {
    if (e.t === "hello") {
      // A new connection has forgotten the list: say it again.
      setReport(null);
      told.current = wanted.current.length > 0;
      if (wanted.current.length) player.current?.send(syncMsg(wanted.current));
    } else if (e.t === "sync") setReport({ active: e.active, skipped: e.skipped });
  };
  const onState = (s: PlayerState, detail?: string) => {
    if (s === "live") everLive.current = true;
    // Why video is not running, for Copy diagnostics: the server's own reason, kept until a picture is live again
    // (not the bare "Reconnecting…", and not wiped while the next try is connecting).
    if (s === "live") setProblem("");
    else if ((s === "waiting" || s === "closed") && detail && detail !== RECONNECTING) setProblem(detail);
    if (s === "unsupported" || (s === "closed" && !everLive.current)) setFallback(detail ?? "");
  };
  const tick = (key: string, v: boolean) =>
    setUnticked((cur) => {
      const n = new Set(cur);
      if (v) n.delete(key);
      else n.add(key);
      saveUnticked(n);
      return n;
    });
  const press = (code: number) => {
    player.current?.send(keyMsg("down", code));
    player.current?.send(keyMsg("up", code));
  };
  const skippedBy = new Map((report?.skipped ?? []).map((k) => [k.serial, k.reason]));
  const changeTicks = (next: (cur: Set<string>) => Set<string>) =>
    setUnticked((cur) => {
      const n = next(cur);
      saveUnticked(n);
      return n;
    });

  if (fallback) {
    const shots = (
      <div className={fs.on ? "min-w-0 flex-1 overflow-y-auto" : undefined}>
        <div className="mb-5 flex flex-wrap items-center gap-3 rounded-md border border-line bg-panel px-3 py-2 text-muted">
          <span className="max-w-[70ch]">Live video isn't available: {asSentence(fallback)} Showing screenshots instead.</span>
          <button
            className="btn small"
            onClick={() => {
              everLive.current = false;
              setFallback("");
            }}
          >
            Try live video again
          </button>
          <DiagnosticsButton phone={current} stats={null} fallback={fallback} />
        </div>
        <ShotScreen serial={serial} />
      </div>
    );
    return fs.on ? (
      <div className="flex h-[calc(100dvh-4.5rem)] gap-3">
        <Filmstrip phones={phones} serial={serial} />
        {shots}
      </div>
    ) : (
      shots
    );
  }

  const landscape = shape ? shape.w > shape.h : false;
  const picture = (
    <StreamCanvas
      serial={serial}
      profile="focus"
      interactive
      restartKey={current.temp_level}
      playerRef={player}
      onEvent={onEvent}
      onState={onState}
      onStats={setStats}
      onShape={(w, h) => setShape((s) => (s && s.w === w && s.h === h ? s : { w, h }))}
    />
  );
  // Full screen: the cockpit. The phone at the height the window gives it, the controls in a narrow rail, and every other
  // phone live in the room that is left. Nothing is laid over the phone: the bar above is a row of its own.
  if (fs.on)
    return (
      <div className="flex h-[calc(100dvh-4.5rem)] gap-3">
        <div className="flex shrink-0 items-center" style={{ width: cockpitPhoneWidth(shape) }}>
          <div className="w-full rounded-[2rem] border-[4px] border-ink bg-ink p-2.5 shadow-xl">
            <div className="relative overflow-hidden rounded-[1.4rem] bg-[#26354b]" style={{ aspectRatio: shape ? `${shape.w} / ${shape.h}` : "9 / 19.5" }}>
              {picture}
            </div>
          </div>
        </div>
        {toolsOpen && (
          <CockpitRail
            current={current}
            ticked={others.filter((p) => !unticked.has(p.serial))}
            syncOn={syncOn}
            syncLine={report ? syncSummary(ticked.length, report.skipped.length) : null}
            onSync={() => {
              setReport(null);
              setSyncOn((v) => !v);
            }}
            onTickAll={() => changeTicks((cur) => tickAllOf(cur, otherSerials))}
            onTickNone={() => changeTicks((cur) => tickNoneOf(cur, otherSerials))}
            onKey={press}
            onWake={() => player.current?.send(wakeMsg())}
            onGesture={(g) => player.current?.send(gestureMsg(g))}
            onText={(t) => player.current?.send(t.length > 100 ? pasteMsg(t) : textMsg(t))}
            stats={stats}
            problem={problem}
            others={shown.length}
            live={tiles.live.size}
          />
        )}
        <CockpitWall phones={shown} unticked={unticked} onTick={tick} tiles={tiles} enabled={support.ok && visible} syncOn={syncOn} skipped={skippedBy} />
      </div>
    );
  return (
    <div className="flex flex-col gap-6 lg:flex-row lg:items-start">
      <div className={`mx-auto w-full shrink-0 ${landscape ? "max-w-[44rem]" : "max-w-[24rem]"}`}>
        <div className="rounded-[2rem] border-[4px] border-ink bg-ink p-2.5 shadow-xl">
          <div
            className="relative max-w-full overflow-hidden rounded-[1.4rem] bg-[#26354b]"
            style={{ aspectRatio: shape ? `${shape.w} / ${shape.h}` : "9 / 19.5" }}
          >
            {picture}
          </div>
        </div>
        <div className="mt-3 grid grid-cols-3 gap-2">
          {[
            ["back", "Back"],
            ["home", "Home"],
            ["recents", "Recent apps"],
          ].map(([k, label]) => (
            <button key={k} className="btn" onClick={() => press(KEYCODE[k])}>
              {label}
            </button>
          ))}
        </div>
        {stats && (
          <p className="mt-2 text-center text-[0.85rem] text-muted">
            {stats.fps} frames a second
            {stats.rttMs != null && <> · link delay {stats.rttMs} ms</>}
            {" · "}{describeVideo(stats.engine, stats.bufferMs)}
          </p>
        )}
        <div className="mt-3 flex justify-center">
          <DiagnosticsButton phone={current} stats={stats} fallback="" problem={problem} />
        </div>
      </div>

      <div className="grid flex-1 gap-5">
        <div className="rounded-lg border border-line bg-panel p-4">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h2 className="font-semibold">Control all phones</h2>
              <p className="max-w-[52ch] text-[0.9rem] text-muted">Everything you do on this screen is repeated on the ticked phones. A phone that is turned sideways skips taps and swipes.</p>
            </div>
            <button
              role="switch"
              aria-checked={syncOn}
              className={`btn ${syncOn ? "primary" : ""}`}
              onClick={() => {
                setReport(null);
                setSyncOn((v) => !v);
              }}
            >
              {syncOn ? "On" : "Off"}
            </button>
          </div>
          {syncOn && (
            <p role="status" className="mt-3 rounded-md border border-cobalt/30 bg-cobalt/10 px-3 py-2 font-medium">
              {report ? syncSummary(ticked.length, report.skipped.length) : "Starting sync…"}
            </p>
          )}
          {others.length ? (
            <div className="mt-4 grid grid-cols-4 gap-x-3 gap-y-4 sm:grid-cols-5">
              {others.map((p) => (
                <StripTile key={p.serial} phone={p} ticked={!unticked.has(p.serial)} onTick={(v) => tick(p.serial, v)} skip={syncOn ? skippedBy.get(p.serial) : undefined} tiles={tiles} enabled={syncOn && visible} />
              ))}
            </div>
          ) : (
            <p className="mt-3 text-muted">No other phones are ready.</p>
          )}
        </div>

        <div className="rounded-lg border border-line bg-panel p-4">
          <h2 className="mb-2 font-semibold">Type on the phone</h2>
          <p className="mb-2 max-w-[60ch] text-[0.9rem] text-muted">Click the screen, then type: keys go straight to the phone. Ctrl+V pastes your clipboard. This box is for longer text.</p>
          <form
            className="flex gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              if (!text) return;
              player.current?.send(text.length > 100 ? pasteMsg(text) : textMsg(text));
              setText("");
            }}
          >
            <input className="field" value={text} onChange={(e) => setText(e.target.value)} placeholder="Tap a text box on the phone first" />
            <button className="btn primary">Send</button>
          </form>
          <div className="mt-2 flex gap-2">
            <button className="btn small" onClick={() => press(66)}>
              Enter
            </button>
            <button className="btn small" onClick={() => press(67)}>
              Delete
            </button>
          </div>
        </div>
        <div className="rounded-lg border border-line bg-panel p-4">
          <h2 className="mb-2 font-semibold">Gestures</h2>
          <GestureButtons onGesture={(g) => player.current?.send(gestureMsg(g))} columns="grid-cols-3 sm:grid-cols-5" />
          <p className="mt-2 text-[0.9rem] text-muted">{gestureTarget(ticked.length, { main: true, sync: syncOn })}</p>
          <div className="mt-3 max-w-[26rem] border-t border-line pt-3">
            <RepeatPanel serials={repeatTargets(serial, ticked, syncOn)} who={repeatWho(repeatTargets(serial, ticked, syncOn).length, true)} repeats={repeating.repeats} reload={repeating.reload} />
          </div>
        </div>
        <div className="rounded-lg border border-line bg-panel p-4">
          <h2 className="mb-2 font-semibold">Buttons</h2>
          <div className="flex flex-wrap gap-2">
            {[
              ["power", "Power"],
              ["volume_up", "Volume up"],
              ["volume_down", "Volume down"],
            ].map(([k, label]) => (
              <button key={k} className="btn" onClick={() => press(KEYCODE[k])}>
                {label}
              </button>
            ))}
            <button className="btn" onClick={() => player.current?.send(wakeMsg())}>
              Wake
            </button>
          </div>
        </div>
        <p className="max-w-[60ch] text-[0.9rem] text-muted">
          "Link delay" is the round trip from this page to the dashboard, not the delay from phone to picture. "Compatibility video" means the page was opened over plain http; its buffer figure is how far the picture runs behind the newest one received, and the https address gives the fast mode. For the lowest delay on a Mac or PC next to the farm, use{" "}
          <code className="rounded bg-white px-1 text-ink">pf-view</code> (guide section 8).
        </p>
      </div>
    </div>
  );
}

export default function ScreenPage({ serial }: { serial: string }) {
  const { data } = usePoll<PhonesData>("/api/phones", 5000);
  const phones = data?.phones ?? [];
  const current = phones.find((p) => p.serial === serial);
  const ready = phones.filter((p) => p.state === "device");

  // Remember that focus was the last view, and on which phone, so the Screen link comes back to it.
  useEffect(() => {
    writeView("focus");
    if (serial) writeLast(serial);
  }, [serial]);

  const fs = useFullScreenState();
  const [toolsOpen, setToolsOpen] = useState(() => toolsOpenByDefault(window.innerWidth));
  const readySerials = ready.map((p) => p.serial);
  const go = (target: string | null) => target && navigate(`/screen/${encodeURIComponent(target)}`);
  useScreenShortcuts({
    wall: () => {
      writeView("wall");
      navigate("/screen");
    },
    fullscreen: fs.toggle,
    prev: () => go(neighbor(readySerials, serial, -1)),
    next: () => go(neighbor(readySerials, serial, 1)),
  });

  // Where every other phone sits in the full-screen grid: opening one from there gives its slot to the phone that was open.
  const [slots, setSlots] = useState<Slots | null>(null);
  const slotted = reconcileSlots(slots, phones.map((p) => p.serial), serial);
  if (slotted !== slots) setSlots(slotted);

  const toWall = () => {
    writeView("wall");
    navigate("/screen");
  };
  const toolsButton = current?.state === "device" && (
    <button className="btn" onClick={() => setToolsOpen((o) => !o)} aria-pressed={toolsOpen}>
      {toolsOpen ? "Hide tools" : "Show tools"}
    </button>
  );

  return (
    <div>
      {fs.on ? (
        <ScreenBar
          solid
          identity={
            current && (
              <>
                <Tape phone={current} size="md" />
                <span className="truncate text-muted">{current.model}</span>
                <Battery level={current.battery} />
                <Temp value={current.temp} level={current.temp_level} />
              </>
            )
          }
        >
          <ViewSwitch view="focus" onChange={toWall} />
          {toolsButton}
          <button className="btn" onClick={fs.toggle} title="Ctrl+Alt+F">
            Exit full screen
          </button>
        </ScreenBar>
      ) : (
        <PageHead title={current ? `${phoneName(current)} screen` : "Screen"}>
          {current && (
            <span className="flex items-center gap-3 text-[0.95rem]">
              <Battery level={current.battery} />
              <Temp value={current.temp} level={current.temp_level} />
              <span className="text-muted">{current.model}</span>
            </span>
          )}
          <button className="btn" onClick={fs.toggle} title="Ctrl+Alt+F">
            Full screen
          </button>
          <ViewSwitch view="focus" onChange={toWall} />
        </PageHead>
      )}
      {!(fs.on && current?.state === "device") && (
        <nav className="-mx-1 mb-5 flex gap-2 overflow-x-auto px-1 pb-1" aria-label="Choose a phone">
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
      )}
      {current?.state === "device" ? (
        <FocusView key={serial} serial={serial} phones={phones} current={current} toolsOpen={toolsOpen} slots={slotted} />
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
