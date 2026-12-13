import { useEffect, useState } from "react";
import { phoneName, type Phone } from "../api";
import { navigate } from "../App";
import { skipReasonText } from "../stream/sync";
import { canStream } from "../streamable";
import StreamCanvas from "./StreamCanvas";
import type { LiveTiles } from "./useLiveTiles";
import { Battery, Dot, Temp, stateColor, stateText } from "./ui";

/** One phone in a grid: live video while the tile has a place in the live budget, a snapshot otherwise. Pointing at it asks
 * for it to be live; clicking opens that phone's Focus. The circle in the corner ticks it for "Control all phones". */
export default function WallTile({
  phone,
  width,
  height,
  ticked,
  onTick,
  tiles,
  enabled,
  ringed = ticked,
  skip,
}: {
  phone: Phone;
  width: number;
  height: number;
  ticked: boolean;
  onTick: (v: boolean) => void;
  tiles: LiveTiles;
  enabled: boolean;
  /** Draw the blue ring of a ticked phone. Off while nothing is being repeated, so the ring always means "taps go here". */
  ringed?: boolean;
  /** Why "Control all phones" is leaving this phone out right now (the server's reason), if it is. */
  skip?: string;
}) {
  const ready = phone.state === "device";
  const live = tiles.live.has(phone.serial);
  const stamp = tiles.stampFor(phone.serial);
  const snap = `/api/phones/${encodeURIComponent(phone.serial)}/thumb.jpg?max_age=${Math.max(5, tiles.snapshotSeconds - 5)}&t=${stamp}`;
  const [imgOk, setImgOk] = useState(true);
  useEffect(() => setImgOk(true), [stamp]);
  const name = phoneName(phone);
  // Battery and temperature only when the name still fits beside them: "PF-02" and the two readings need about 150 px.
  const roomy = width >= 150;
  const note = ready ? (canStream(phone) ? "" : stateText(phone)) : stateText(phone);
  return (
    <div
      ref={tiles.tileRef(phone.serial)}
      onPointerEnter={() => enabled && tiles.pin(phone.serial, true)}
      onPointerLeave={() => tiles.pin(phone.serial, false)}
      onFocus={() => enabled && tiles.pin(phone.serial, true)}
      onBlur={() => tiles.pin(phone.serial, false)}
      style={{ width, height }}
      className={`relative box-border overflow-hidden rounded-lg border-2 bg-[#26354b] ${ringed && ready ? "border-cobalt" : "border-ink"}`}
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
      {skip ? (
        <span className="pointer-events-none absolute inset-x-0 top-0 bg-hot/90 px-1 py-0.5 text-center text-[0.65rem] leading-tight font-semibold text-white">{skipReasonText(skip)}</span>
      ) : (
        note && ready && <span className="pointer-events-none absolute inset-x-0 top-0 bg-warn/90 px-1 py-0.5 text-center text-[0.65rem] leading-tight font-semibold text-white">{note}</span>
      )}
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
