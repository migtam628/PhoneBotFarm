import { useState } from "react";
import type { Phone } from "../api";
import { describeFrames, describeVideo, type StreamStats } from "../stream/player";
import { gestureTarget } from "../gestures";
import { repeatTargets, repeatWho } from "../repeats";
import DiagnosticsButton from "./DiagnosticsButton";
import GestureButtons from "./GestureButtons";
import RepeatPanel, { useRepeats } from "./RepeatPanel";
import { Tape } from "./ui";

/** Android key codes for the buttons on the rail. */
const BACK = 4;
const HOME = 3;
const RECENTS = 187;
const POWER = 26;
const VOLUME_UP = 24;
const VOLUME_DOWN = 25;
const ENTER = 66;
const DELETE = 67;

/** The most phones named in "Control all phones"; the rest are counted. */
const NAMED = 6;

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="rounded-lg border border-line bg-panel p-3">
      <h2 className="mb-2 font-semibold">{title}</h2>
      {children}
    </section>
  );
}

/** The narrow column of controls between the open phone and the others (the full-screen Focus). */
export default function CockpitRail({
  current,
  ticked,
  syncOn,
  syncLine,
  onSync,
  onTickAll,
  onTickNone,
  onKey,
  onWake,
  onGesture,
  onText,
  stats,
  problem,
  others,
  live,
}: {
  current: Phone;
  /** The other phones that are ticked, which taps are repeated on while the switch is on. */
  ticked: Phone[];
  syncOn: boolean;
  /** What the server says it is doing, or null while it is starting. */
  syncLine: string | null;
  onSync: () => void;
  onTickAll: () => void;
  onTickNone: () => void;
  onKey: (code: number) => void;
  onWake: () => void;
  /** Play a gesture (its key) on this phone, and on the ticked ones while the switch is on. */
  onGesture: (key: string) => void;
  onText: (text: string) => void;
  stats: StreamStats | null;
  problem: string;
  /** How many other phones there are, and how many of them are streaming live. */
  others: number;
  live: number;
}) {
  const [text, setText] = useState("");
  const { repeats, reload } = useRepeats();
  const targets = repeatTargets(current.serial, ticked.map((p) => p.serial), syncOn);
  return (
    <aside aria-label="Phone controls" className="flex w-[15.25rem] shrink-0 flex-col gap-2.5 overflow-y-auto pr-1">
      <section className="rounded-lg border border-line bg-panel p-3">
        <div className="flex items-center justify-between gap-2">
          <h2 className="font-semibold">Control all phones</h2>
          <button role="switch" aria-checked={syncOn} aria-label="Control all phones" className={`btn small ${syncOn ? "primary" : ""}`} onClick={onSync}>
            {syncOn ? "On" : "Off"}
          </button>
        </div>
        {syncOn ? (
          <p role="status" className="mt-2 rounded-md border border-cobalt/30 bg-cobalt/10 px-2.5 py-1.5 text-[0.9rem] font-medium">
            {syncLine ?? "Starting sync…"}
          </p>
        ) : (
          <p className="mt-1.5 text-[0.85rem] text-muted">Turn on to repeat what you do here on the ticked phones. Tick a phone with the circle on its tile.</p>
        )}
        {syncOn && ticked.length > 0 && (
          <div className="mt-2 flex flex-wrap items-center gap-1.5" aria-label="Ticked phones">
            {ticked.slice(0, NAMED).map((p) => (
              <Tape key={p.serial} phone={p} size="sm" />
            ))}
            {ticked.length > NAMED && <span className="text-[0.8rem] text-muted">and {ticked.length - NAMED} more</span>}
          </div>
        )}
        <div className="mt-2 flex gap-2">
          <button className="btn small" onClick={onTickAll} disabled={others === 0}>
            Tick all
          </button>
          <button className="btn small" onClick={onTickNone} disabled={others === 0}>
            Tick none
          </button>
        </div>
      </section>

      <Section title="On the phone">
        <div className="grid grid-cols-3 gap-1.5">
          <button className="btn small px-1" onClick={() => onKey(BACK)}>
            Back
          </button>
          <button className="btn small px-1" onClick={() => onKey(HOME)}>
            Home
          </button>
          <button className="btn small px-1" onClick={() => onKey(RECENTS)}>
            Recents
          </button>
        </div>
      </Section>

      <Section title="Gestures">
        <GestureButtons onGesture={onGesture} />
        <p className="mt-2 text-[0.85rem] text-muted">{gestureTarget(ticked.length, { main: true, sync: syncOn })}</p>
        <div className="mt-3 border-t border-line pt-2.5">
          <RepeatPanel serials={targets} who={repeatWho(targets.length, true)} repeats={repeats} reload={reload} />
        </div>
      </Section>

      <Section title="Buttons">
        <div className="grid grid-cols-2 gap-1.5">
          <button className="btn small" onClick={() => onKey(POWER)}>
            Power
          </button>
          <button className="btn small" onClick={onWake}>
            Wake
          </button>
          <button className="btn small" onClick={() => onKey(VOLUME_UP)}>
            Volume up
          </button>
          <button className="btn small" onClick={() => onKey(VOLUME_DOWN)}>
            Volume down
          </button>
        </div>
      </Section>

      <Section title="Type on the phone">
        <form
          className="flex gap-1.5"
          onSubmit={(e) => {
            e.preventDefault();
            if (!text) return;
            onText(text);
            setText("");
          }}
        >
          <input className="field min-w-0" aria-label="Text to send to the phone" value={text} onChange={(e) => setText(e.target.value)} placeholder="Tap a text box first" />
          <button className="btn small primary">Send</button>
        </form>
        <div className="mt-1.5 flex gap-1.5">
          <button className="btn small" onClick={() => onKey(ENTER)}>
            Enter
          </button>
          <button className="btn small" onClick={() => onKey(DELETE)}>
            Delete
          </button>
        </div>
      </Section>

      <footer className="mt-auto rounded-lg border border-line bg-panel p-3 text-[0.85rem] text-muted">
        <p aria-label="Video figures">
          {stats ? (
            <>
              {describeFrames(stats.fps)}
              {stats.rttMs != null && <> · link delay {stats.rttMs} ms</>}
              {" · "}
              {describeVideo(stats.engine, stats.bufferMs)}
            </>
          ) : (
            "Waiting for the picture"
          )}
        </p>
        <p className="mt-0.5">
          {others} other {others === 1 ? "phone" : "phones"}, {live} live
        </p>
        <div className="mt-2">
          <DiagnosticsButton phone={current} stats={stats} fallback="" problem={problem} />
        </div>
        <details className="mt-2">
          <summary className="cursor-pointer font-medium text-ink">About these controls</summary>
          <p className="mt-1">Click the screen, then type: keys go straight to the phone, and Ctrl+V pastes. The box above is for longer text. A phone that is turned sideways skips taps and swipes while phones are controlled together.</p>
          <p className="mt-1">
            "Link delay" is the round trip from this page to the dashboard, not the delay from phone to picture. A screen that is not changing sends no new frames. "Compatibility video" means the page was opened over plain http; its buffer figure is how far the picture runs behind the newest one received, and the https address gives the fast mode. For the lowest delay on a Mac or PC next to the farm, use <code className="rounded bg-white px-1 text-ink">pf-view</code> (guide section 8).
          </p>
        </details>
      </footer>
    </aside>
  );
}
