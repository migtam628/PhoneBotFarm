import { useRef } from "react";
import type { Phone } from "../api";
import { fitGrid } from "../gridFit";
import WallTile from "./WallTile";
import { useElementSize } from "./useElementSize";
import type { LiveTiles } from "./useLiveTiles";

const GAP = 8;

/** The other phones, live, beside the one that is open: as big as they can be in the room there is. Clicking one opens it
 * in the big slot (the open phone takes its place); the corner circle ticks it for "Control all phones". With more phones
 * than fit at a usable size the grid scrolls. */
export default function CockpitWall({
  phones,
  unticked,
  onTick,
  tiles,
  enabled,
  syncOn,
  skipped,
}: {
  phones: Phone[];
  unticked: Set<string>;
  onTick: (serial: string, on: boolean) => void;
  tiles: LiveTiles;
  enabled: boolean;
  /** Whether taps are being repeated: the blue ring on a ticked phone only shows then. */
  syncOn: boolean;
  skipped: Map<string, string>;
}) {
  const box = useRef<HTMLDivElement>(null);
  const size = useElementSize(box);
  const grid = fitGrid(phones.length, size.w, size.h, { gap: GAP });
  return (
    <div ref={box} data-testid="cockpit-wall" aria-label="The other phones" role="group" className={`min-h-0 min-w-0 flex-1 ${grid.scroll ? "overflow-y-auto" : "overflow-hidden"}`}>
      {phones.length === 0 ? (
        <p className="rounded-lg border border-dashed border-line bg-panel p-6 text-muted">No other phones yet. Plug one in and it appears here within a few seconds.</p>
      ) : (
        <div className="grid min-h-full content-start justify-start" style={{ gridTemplateColumns: `repeat(${Math.max(grid.cols, 1)}, ${grid.tileWidth}px)`, gridAutoRows: `${grid.tileHeight}px`, gap: GAP }}>
          {grid.cols > 0 &&
            phones.map((p) => (
              <WallTile
                key={p.serial}
                phone={p}
                width={grid.tileWidth}
                height={grid.tileHeight}
                ticked={!unticked.has(p.serial)}
                ringed={syncOn && !unticked.has(p.serial)}
                skip={syncOn ? skipped.get(p.serial) : undefined}
                onTick={(v) => onTick(p.serial, v)}
                tiles={tiles}
                enabled={enabled}
              />
            ))}
        </div>
      )}
    </div>
  );
}
