import { useEffect, useMemo, useRef, useState } from "react";
import { usePoll, type PhonesData } from "../api";
import { navigate } from "../App";
import { useTabVisible } from "../components/StreamCanvas";
import { useLiveTiles } from "../components/useLiveTiles";
import WallTile from "../components/WallTile";
import GestureMenu from "../components/GestureMenu";
import { useElementSize } from "../components/useElementSize";
import ViewSwitch from "../components/ViewSwitch";
import ScreenBar from "../components/ScreenBar";
import { useFullScreenState } from "../components/useFullScreen";
import { useScreenShortcuts } from "../components/useScreenShortcuts";
import { ErrorLine, PageHead } from "../components/ui";
import { fitGrid } from "../gridFit";
import { gestureTargets } from "../gestures";
import { pickFocus, readLast, writeView } from "../screenView";
import { browserEnv, streamSupport } from "../stream/player";
import { canStream } from "../streamable";
import { readUnticked, saveUnticked } from "../syncTicks";

const GAP = 8;

/** Every phone on one screen, as big as they can be: live tiles up to the budget, snapshots for the rest. */
export default function WallView() {
  const { data, error } = usePoll<PhonesData>("/api/phones", 5000);
  const phones = useMemo(() => data?.phones ?? [], [data]);
  const visible = useTabVisible();
  const support = useMemo(() => streamSupport(browserEnv()), []);
  const [paused, setPaused] = useState(false);
  const [unticked, setUnticked] = useState<Set<string>>(readUnticked);
  const box = useRef<HTMLDivElement>(null);
  const size = useElementSize(box);

  useEffect(() => writeView("wall"), []);

  const enabled = support.ok && visible && !paused;
  const streamable = useMemo(() => phones.filter(canStream).map((p) => p.serial), [phones]);
  const tickedSet = useMemo(() => new Set(streamable.filter((s) => !unticked.has(s))), [streamable, unticked]);
  const tiles = useLiveTiles(streamable, { enabled, ticked: tickedSet });
  const grid = fitGrid(phones.length, size.w, size.h, { gap: GAP });
  const ready = phones.filter((p) => p.state === "device").map((p) => p.serial);
  const fs = useFullScreenState();
  const openFocus = () => {
    const target = pickFocus(readLast(), ready);
    if (target) navigate(`/screen/${encodeURIComponent(target)}`);
  };
  useScreenShortcuts({ focus: openFocus, fullscreen: fs.toggle });
  const tick = (serial: string, on: boolean) =>
    setUnticked((cur) => {
      const n = new Set(cur);
      if (on) n.delete(serial);
      else n.add(serial);
      saveUnticked(n);
      return n;
    });

  const controls = (
    <>
      <span className="mr-2 text-muted" role="status">
        {data ? `${phones.length} ${phones.length === 1 ? "phone" : "phones"}, ${tiles.live.size} live` : "Loading phones…"}
      </span>
      <GestureMenu serials={gestureTargets(phones, unticked)} />
      <button className="btn" disabled={!support.ok} title={support.ok ? "Stop the live video; still pictures stay" : support.message} onClick={() => setPaused((p) => !p)}>
        {paused ? "Resume live wall" : "Pause live wall"}
      </button>
      <button className="btn" onClick={fs.toggle} title="Ctrl+Alt+F">
        {fs.on ? "Exit full screen" : "Full screen"}
      </button>
      <ViewSwitch view="wall" focusDisabled={!ready.length} onChange={openFocus} />
    </>
  );

  return (
    <div>
      {fs.on ? <ScreenBar>{controls}</ScreenBar> : <PageHead title="Screen">{controls}</PageHead>}
      <ErrorLine text={error} />
      {!support.ok && <p className="mb-3 max-w-[75ch] text-muted">The wall shows still pictures that refresh every {tiles.snapshotSeconds} seconds. {support.message}</p>}
      <div ref={box} data-testid="wall-box" className={`${grid.scroll ? "overflow-y-auto" : "overflow-hidden"}`} style={{ height: fs.on ? "calc(100dvh - 1rem)" : "calc(100dvh - 11rem)", minHeight: "20rem" }}>
        {data && !phones.length ? (
          <p className="rounded-lg border border-dashed border-line bg-panel p-6 text-muted">No phones found. Plug one in and it appears here within a few seconds.</p>
        ) : (
          <div
            className="grid min-h-full content-center justify-center"
            style={{ gridTemplateColumns: `repeat(${Math.max(grid.cols, 1)}, ${grid.tileWidth}px)`, gridAutoRows: `${grid.tileHeight}px`, gap: GAP }}
          >
            {grid.cols > 0 &&
              phones.map((p) => (
                <WallTile key={p.serial} phone={p} width={grid.tileWidth} height={grid.tileHeight} ticked={!unticked.has(p.serial)} onTick={(v) => tick(p.serial, v)} tiles={tiles} enabled={enabled} />
              ))}
          </div>
        )}
      </div>
    </div>
  );
}
