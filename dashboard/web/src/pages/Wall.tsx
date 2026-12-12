import { useEffect, useMemo, useRef, useState } from "react";
import { phoneName, usePoll, type Phone, type PhonesData } from "../api";
import { navigate } from "../App";
import StreamCanvas, { useTabVisible } from "../components/StreamCanvas";
import { useLiveTiles, type LiveTiles } from "../components/useLiveTiles";
import ViewSwitch from "../components/ViewSwitch";
import ScreenBar from "../components/ScreenBar";
import { useFullScreenState } from "../components/useFullScreen";
import { useScreenShortcuts } from "../components/useScreenShortcuts";
import { Battery, Dot, ErrorLine, PageHead, Temp, stateColor, stateText } from "../components/ui";
import { fitGrid } from "../gridFit";
import { pickFocus, readLast, writeView } from "../screenView";
import { browserEnv, streamSupport } from "../stream/player";
import { canStream } from "../streamable";
import { readUnticked, saveUnticked } from "../syncTicks";

const GAP = 8;

function WallTile({ phone, width, height, ticked, onTick, tiles, enabled }: { phone: Phone; width: number; height: number; ticked: boolean; onTick: (v: boolean) => void; tiles: LiveTiles; enabled: boolean }) {
  const ready = phone.state === "device";
  const live = tiles.live.has(phone.serial);
  const stamp = tiles.stampFor(phone.serial);
  const snap = `/api/phones/${encodeURIComponent(phone.serial)}/thumb.jpg?max_age=${Math.max(5, tiles.snapshotSeconds - 5)}&t=${stamp}`;
  const [imgOk, setImgOk] = useState(true);
  useEffect(() => setImgOk(true), [stamp]);
  const name = phoneName(phone);
  const roomy = width >= 120;
  const note = ready ? (canStream(phone) ? "" : stateText(phone)) : stateText(phone);
  return (
    <div
      ref={tiles.tileRef(phone.serial)}
      onPointerEnter={() => enabled && tiles.pin(phone.serial, true)}
      onPointerLeave={() => tiles.pin(phone.serial, false)}
      onFocus={() => enabled && tiles.pin(phone.serial, true)}
      onBlur={() => tiles.pin(phone.serial, false)}
      style={{ width, height }}
      className={`relative box-border overflow-hidden rounded-lg border-2 bg-[#26354b] ${ticked && ready ? "border-cobalt" : "border-ink"}`}
    >
      <button className="block size-full" onClick={() => navigate(`/screen/${encodeURIComponent(phone.serial)}`)} title={`Open ${name}'s screen${phone.hint && !ready ? `: ${phone.hint}` : ""}`} aria-label={`Open ${name}'s screen`}>
        {ready && live ? (
          <StreamCanvas serial={phone.serial} profile="wall" quiet fit="cover" restartKey={phone.temp_level} poster={snap} onStats={(st) => tiles.report(phone.serial, st)} />
        ) : ready && imgOk ? (
          <img src={snap} alt="" className="size-full object-cover" onError={() => setImgOk(false)} loading="lazy" />
        ) : (
          <span className="flex size-full flex-col items-center justify-center gap-1 p-1 text-center text-[0.7rem] leading-tight text-white/80">
            <Dot color={stateColor(phone)} />
            {stateText(phone)}
          </span>
        )}
      </button>
      {note && ready && <span className="pointer-events-none absolute inset-x-0 top-0 bg-warn/90 px-1 py-0.5 text-center text-[0.65rem] leading-tight font-semibold text-white">{note}</span>}
      <span className="pointer-events-none absolute inset-x-0 bottom-0 flex items-center gap-1 bg-gradient-to-t from-black/80 to-transparent px-1 pt-3 pb-0.5 text-white">
        <Dot color={stateColor(phone)} className="size-1.5 shrink-0" />
        <span className="min-w-0 flex-1 truncate text-[0.7rem] leading-tight font-semibold">{name}</span>
        {roomy && ready && (
          <span className="flex shrink-0 items-center gap-1.5 text-[0.7rem]">
            <Battery level={phone.battery} />
            <Temp value={phone.temp} level={phone.temp_level} />
          </span>
        )}
      </span>
      {ready && (
        <label className="absolute top-0.5 left-0.5 flex size-5 cursor-pointer items-center justify-center rounded-full bg-white/90" title={ticked ? "Included when controlling all phones" : "Left out when controlling all phones"}>
          <input type="checkbox" className="size-3 accent-[var(--color-cobalt)]" checked={ticked} onChange={(e) => onTick(e.target.checked)} aria-label={`Control ${name} too`} />
        </label>
      )}
    </div>
  );
}

/** Every phone on one screen, as big as they can be: live tiles up to the budget, snapshots for the rest. */
export default function WallView() {
  const { data, error } = usePoll<PhonesData>("/api/phones", 5000);
  const phones = useMemo(() => data?.phones ?? [], [data]);
  const visible = useTabVisible();
  const support = useMemo(() => streamSupport(browserEnv()), []);
  const [paused, setPaused] = useState(false);
  const [unticked, setUnticked] = useState<Set<string>>(readUnticked);
  const box = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ w: 0, h: 0 });

  useEffect(() => writeView("wall"), []);
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const measure = () => setSize({ w: Math.floor(el.clientWidth), h: Math.floor(el.clientHeight) });
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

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
