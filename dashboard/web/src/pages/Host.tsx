import type { ReactNode } from "react";
import { api, bytes, duration, usePoll, type HostInfo, type PowerStatus } from "../api";
import { navigate } from "../App";
import { ConfirmButton, Dot, ErrorLine, PageHead, Section, useAction } from "../components/ui";

function Row({ k, children }: { k: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-[9.5rem_1fr] gap-3 border-t border-line py-2 first:border-t-0 sm:grid-cols-[11rem_1fr]">
      <dt className="text-muted">{k}</dt>
      <dd className="min-w-0">{children}</dd>
    </div>
  );
}

function Meter({ used, total }: { used?: number; total?: number }) {
  if (!total) return <span className="text-muted">–</span>;
  const pct = Math.round(((used ?? 0) / total) * 100);
  const color = pct >= 90 ? "var(--color-hot)" : pct >= 75 ? "var(--color-warn)" : "var(--color-ink)";
  return (
    <span className="flex items-center gap-3">
      <span className="h-2 w-28 overflow-hidden rounded-full bg-line" aria-hidden>
        <span className="block h-full rounded-full" style={{ width: `${pct}%`, background: color }} />
      </span>
      <span className="reading">
        {bytes(used)} of {bytes(total)}
      </span>
    </span>
  );
}

const SERVICE_COLOR: Record<string, string> = { active: "var(--color-ok)", activating: "var(--color-warn)", failed: "var(--color-hot)", inactive: "var(--color-gone)" };
const SERVICE_TEXT: Record<string, string> = { active: "Running", activating: "Starting", failed: "Failed", inactive: "Stopped", unknown: "Not managed by systemd here" };

function Power() {
  const { data, error, setData } = usePoll<PowerStatus>("/api/power", 15000);
  const { busy, run } = useAction();
  if (error && !data)
    return (
      <Section title="Hub power">
        <p className="text-hot">{error}</p>
      </Section>
    );
  if (!data) return null;
  if (!data.configured)
    return (
      <Section title="Hub power">
        <p className="mb-3 max-w-[60ch] text-muted">Add the smart plug that powers the USB hub (the Kasa EP25 from the equipment list) to see its wattage and power-cycle the hub from here.</p>
        <button className="btn" onClick={() => navigate("/settings")}>
          Set up the plug
        </button>
      </Section>
    );
  const e = data.energy ?? {};
  return (
    <Section title="Hub power" aside={<span className="text-muted">{data.alias} {data.model ? `(${data.model})` : ""}</span>}>
      <dl className="mb-4">
        <Row k="Hub">
          <span className="flex items-center gap-2 font-medium">
            <Dot color={data.on ? "var(--color-ok)" : "var(--color-gone)"} /> {data.on ? "On" : "Off"}
          </span>
        </Row>
        <Row k="Drawing now">{e.current_consumption != null ? <span className="reading text-lg">{e.current_consumption.toFixed(1)} W</span> : "–"}</Row>
        <Row k="Used today">{e.consumption_today != null ? <span className="reading">{e.consumption_today.toFixed(2)} kWh</span> : "–"}</Row>
        <Row k="Voltage">{e.voltage != null ? <span className="reading">{e.voltage.toFixed(1)} V</span> : "–"}</Row>
      </dl>
      <div className="flex flex-wrap gap-2">
        <ConfirmButton label="Power-cycle the hub" confirm="Turn off for 10 s, then on" disabled={!!busy} onConfirm={() => run("cycle", () => api<PowerStatus>("/api/power/cycle", { body: { seconds: 10 } }), () => "Hub power-cycled. Phones reconnect in about a minute.").then((r) => r && setData(r))} />
        {data.on ? (
          <ConfirmButton label="Turn off" confirm="Turn the hub off" disabled={!!busy} onConfirm={() => run("off", () => api<PowerStatus>("/api/power/off", { method: "POST" }), () => "Hub turned off.").then((r) => r && setData(r))} />
        ) : (
          <button className="btn" disabled={!!busy} onClick={() => run("on", () => api<PowerStatus>("/api/power/on", { method: "POST" }), () => "Hub turned on.").then((r) => r && setData(r))}>
            Turn on
          </button>
        )}
      </div>
      {busy === "cycle" && <p className="mt-2 text-muted">Power-cycling. This takes about 15 seconds.</p>}
    </Section>
  );
}

export default function HostPage() {
  const { data: h, error, reload } = usePoll<HostInfo>("/api/host", 5000);
  const { busy, run } = useAction();
  const act = (key: string, path: string) => run(key, () => api<{ message: string }>(path, { method: "POST" })).then(() => reload());

  return (
    <div>
      <PageHead title={h ? `Host ${h.hostname}` : "Host"} />
      <ErrorLine text={error} />
      {!h && !error && <p className="text-muted">Checking the host computer…</p>}
      {h && (
        <div className="grid gap-5 lg:grid-cols-2">
          <Section title="This computer">
            <dl>
              <Row k="Address on your network">
                <span className="reading">{h.lan_ip || "–"}</span>
              </Row>
              <Row k="Tailscale">
                {!h.tailscale.installed ? (
                  <span className="text-muted">Not installed</span>
                ) : h.tailscale.connected ? (
                  <span className="reading">{h.tailscale.ip}</span>
                ) : (
                  <span className="text-warn">
                    Installed, not signed in. {h.platform === "linux" || !h.platform ? "Run sudo tailscale up" : "Sign in from the Tailscale app"}
                  </span>
                )}
              </Row>
              <Row k="Up for">{duration(h.uptime)}</Row>
              <Row k="Load">
                <span className="reading">
                  {h.load[0].toFixed(2)} <span className="text-muted">now</span> {h.load[2].toFixed(2)} <span className="text-muted">over 15 min, {h.cpus} cores</span>
                </span>
              </Row>
              <Row k="Memory">
                <Meter used={h.memory.used} total={h.memory.total} />
              </Row>
              <Row k="Disk">
                <Meter used={h.disk.used} total={h.disk.total} />
              </Row>
              <Row k="CPU temperature">
                {h.cpu_temp != null ? (
                  <span className="reading" style={{ color: h.cpu_temp >= 85 ? "var(--color-hot)" : h.cpu_temp >= 75 ? "var(--color-warn)" : undefined }}>
                    {h.cpu_temp.toFixed(0)} °C
                  </span>
                ) : (
                  <span className="text-muted">No sensor found</span>
                )}
              </Row>
              <Row k="adb">{h.adb_version ? <span className="reading">{h.adb_version}</span> : <span className="text-hot">Not found</span>}</Row>
            </dl>
          </Section>

          <Section title="Services">
            <dl className="mb-4">
              {h.services.map((s) => (
                <Row key={s.unit} k={s.name}>
                  <span className="flex items-center gap-2">
                    <Dot color={SERVICE_COLOR[s.state] ?? "var(--color-gone)"} className="size-2" />
                    {SERVICE_TEXT[s.state] ?? s.state}
                  </span>
                </Row>
              ))}
              {h.stf.supported !== false && (
                <Row k="STF">
                  {!h.stf.installed ? (
                    <span className="text-muted">Docker isn't installed</span>
                  ) : h.stf.error ? (
                    <span className="text-hot">{h.stf.error}</span>
                  ) : h.stf.containers.length ? (
                    <span className="flex flex-col gap-0.5">
                      {h.stf.containers.map((c) => (
                        <span key={c.name} className="flex items-center gap-2">
                          <Dot color={c.state === "running" ? "var(--color-ok)" : "var(--color-hot)"} className="size-2" />
                          {c.name} <span className="text-muted">{c.status}</span>
                        </span>
                      ))}
                      {h.stf.url && (
                        <a className="mt-1 font-medium text-cobalt hover:underline" href={h.stf.url} target="_blank" rel="noreferrer">
                          Open STF
                        </a>
                      )}
                    </span>
                  ) : (
                    <span className="text-muted">Not running</span>
                  )}
                </Row>
              )}
            </dl>
            <div className="flex flex-wrap gap-2">
              <button className="btn" disabled={!!busy} onClick={() => act("adb", "/api/host/restart-adb")} title="Fixes most offline phones">
                {busy === "adb" ? "Restarting adb" : "Restart adb"}
              </button>
              {h.stf.supported !== false && (
                <button className="btn" disabled={!!busy || !h.stf.containers.length} onClick={() => act("stf", "/api/host/restart-stf")}>
                  {busy === "stf" ? "Restarting STF" : "Restart STF"}
                </button>
              )}
              <ConfirmButton label="Reboot host" confirm="Reboot the host now" disabled={!!busy} onConfirm={() => act("reboot", "/api/host/reboot")} />
            </div>
          </Section>

          <div className="lg:col-span-2">
            <Power />
          </div>
        </div>
      )}
    </div>
  );
}
