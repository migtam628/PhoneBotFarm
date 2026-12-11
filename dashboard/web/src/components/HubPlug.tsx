import { api, type PowerStatus } from "../api";
import { navigate } from "../App";
import { bannerFor } from "../hubPlug";
import { ConfirmButton, Dot, useAction } from "./ui";

type Power = { data: PowerStatus | null; error: string; setData: (p: PowerStatus) => void };

/** The hub's smart plug in the Phones header: state, watts, and a power cycle. */
export default function HubPlug({ power }: { power: Power }) {
  const { data, error, setData } = power;
  const { busy, run } = useAction();
  if (!data && !error) return null;
  if (!data)
    return (
      <span className="rounded-lg border border-hot/30 bg-hot/10 px-3 py-1.5 text-[0.9rem] text-hot" title={error}>
        Smart plug not responding
      </span>
    );
  if (!data.configured)
    return (
      <span className="flex items-center gap-2 rounded-lg border border-line bg-panel px-3 py-1.5">
        <span className="text-muted">No smart plug</span>
        <button className="btn small" onClick={() => navigate("/settings")}>
          Add the plug
        </button>
      </span>
    );
  const watts = data.energy?.current_consumption;
  return (
    <span className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-lg border border-line bg-panel px-3 py-1.5">
      <span className="flex items-center gap-2 font-medium">
        <Dot color={data.on ? "var(--color-ok)" : "var(--color-gone)"} />
        Hub {data.on ? "on" : "off"}
      </span>
      {watts != null && <span className="reading">{watts.toFixed(1)} W</span>}
      {busy === "cycle" ? (
        <span className="text-muted">Cycling, about 15 seconds…</span>
      ) : (
        <ConfirmButton
          label="Power cycle hub"
          confirm="Off for 10 s, then on"
          className="small"
          disabled={!!busy}
          onConfirm={() =>
            run("cycle", () => api<PowerStatus>("/api/power/cycle", { body: { seconds: 10 } }), () => "Hub power-cycled. Phones reconnect in about a minute.").then((r) => r && setData(r))
          }
        />
      )}
    </span>
  );
}

/** Three or more phones gone at once is usually the hub, not the phones. */
export function HubBanner({ offline, power }: { offline: number; power: Power }) {
  // No answer from /api/power yet means "not known"; an error with no answer means a plug is set up but not reachable.
  const configured = power.data ? power.data.configured : !!power.error;
  const text = bannerFor(offline, configured);
  if (!text) return null;
  return (
    <div role="status" className="mb-4 flex flex-wrap items-center gap-3 rounded-lg border border-warn/40 bg-warn/10 px-4 py-3">
      <span className="max-w-[70ch]">{text}</span>
      {!configured && (
        <button className="btn small" onClick={() => navigate("/settings")}>
          Open Settings
        </button>
      )}
    </div>
  );
}
