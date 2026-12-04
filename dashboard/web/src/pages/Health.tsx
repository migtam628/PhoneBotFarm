import { useState } from "react";
import { CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, ago, usePoll, type HealthData, type PhonesData } from "../api";
import { ErrorLine, PageHead, Section, useAction } from "../components/ui";

// Ten distinguishable line colours for up to ten phones, then repeat.
const LINES = ["#2453c8", "#c2352b", "#23845a", "#b8860b", "#7b3fa0", "#0f8b8d", "#d2691e", "#4b5563", "#c0397b", "#5a7d1a"];
const RANGES = [
  { h: 6, label: "6 hours" },
  { h: 24, label: "24 hours" },
  { h: 168, label: "7 days" },
];

function fmtTime(hours: number) {
  return (t: number) => {
    const d = new Date(t * 1000);
    return hours > 48 ? d.toLocaleDateString(undefined, { weekday: "short", hour: "numeric" }) : d.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
  };
}

function Chart({ rows, phones, hidden, unit, hours, refs, domain }: { rows: Record<string, number>[]; phones: string[]; hidden: Set<string>; unit: string; hours: number; refs?: { y: number; label: string; color: string }[]; domain: [number | string, number | string] }) {
  return (
    <div className="h-72 w-full">
      <ResponsiveContainer>
        <LineChart data={rows} margin={{ top: 8, right: 12, bottom: 0, left: -12 }}>
          <CartesianGrid stroke="#d9dfe5" vertical={false} />
          <XAxis dataKey="t" type="number" domain={["dataMin", "dataMax"]} tickFormatter={fmtTime(hours)} tick={{ fill: "#5b6676", fontSize: 12 }} stroke="#cfd6dd" minTickGap={40} />
          <YAxis domain={domain} tick={{ fill: "#5b6676", fontSize: 12 }} stroke="#cfd6dd" unit={unit} width={56} />
          <Tooltip
            labelFormatter={(t) => new Date(Number(t) * 1000).toLocaleString()}
            formatter={(v, n) => [`${v}${unit}`, n]}
            contentStyle={{ borderRadius: 6, border: "1px solid #cfd6dd", fontFamily: "Barlow" }}
          />
          {refs?.map((r) => (
            <ReferenceLine key={r.label} y={r.y} stroke={r.color} strokeDasharray="5 4" label={{ value: r.label, fill: r.color, fontSize: 12, position: "insideTopLeft" }} />
          ))}
          {phones.map((p, i) =>
            hidden.has(p) ? null : <Line key={p} dataKey={p} name={p} stroke={LINES[i % LINES.length]} strokeWidth={2} dot={false} connectNulls isAnimationActive={false} />,
          )}
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}

export default function HealthPage() {
  const [hours, setHours] = useState(24);
  const { data, error, reload } = usePoll<HealthData>(`/api/health?hours=${hours}`, 60000);
  const { data: ph } = usePoll<PhonesData>("/api/phones", 15000);
  const [hidden, setHidden] = useState<Set<string>>(new Set());
  const { busy, run } = useAction();
  const s = ph?.summary;
  const phones = data?.phones ?? [];

  return (
    <div>
      <PageHead title="Health">
        <span className="text-muted">Last check {ago(data?.last_run)}</span>
        <button className="btn" disabled={!!busy} onClick={() => run("run", () => api<{ message: string }>("/api/health/run", { method: "POST" }), (r) => r.message.split("\n").pop()).then(() => reload())}>
          {busy ? "Checking" : "Check now"}
        </button>
      </PageHead>
      <ErrorLine text={error} />
      <div className="mb-4 flex flex-wrap items-center gap-2">
        {RANGES.map((r) => (
          <button key={r.h} className={`btn small ${hours === r.h ? "primary" : ""}`} onClick={() => setHours(r.h)}>
            {r.label}
          </button>
        ))}
        <span className="mx-1 h-6 w-px bg-line" />
        {phones.map((p, i) => (
          <button
            key={p}
            onClick={() =>
              setHidden((h) => {
                const n = new Set(h);
                if (n.has(p)) n.delete(p);
                else n.add(p);
                return n;
              })
            }
            className={`flex items-center gap-1.5 rounded px-1.5 py-0.5 font-cond text-[0.95rem] font-semibold ${hidden.has(p) ? "text-muted line-through" : ""}`}
            aria-pressed={!hidden.has(p)}
            title={hidden.has(p) ? `Show ${p}` : `Hide ${p}`}
          >
            <span className="inline-block h-1 w-4 rounded" style={{ background: LINES[i % LINES.length] }} />
            {p}
          </button>
        ))}
      </div>
      {data && !phones.length ? (
        <p className="rounded-lg border border-dashed border-line bg-panel p-6 text-muted">
          No readings yet. The health check runs every 10 minutes once phones are connected, or press Check now.
        </p>
      ) : (
        <div className="grid gap-5">
          <Section title="Battery temperature">
            <Chart
              rows={data?.temp ?? []}
              phones={phones}
              hidden={hidden}
              unit=" °C"
              hours={hours}
              domain={[20, (max: number) => Math.max(50, Math.ceil(max + 2))] as unknown as [number, number]}
              refs={s ? [{ y: s.temp_warn, label: `Warn ${s.temp_warn} °C`, color: "#c77c02" }, { y: s.temp_unplug, label: `Unplug ${s.temp_unplug} °C`, color: "#c2352b" }] : []}
            />
          </Section>
          <Section title="Battery level">
            <Chart rows={data?.battery ?? []} phones={phones} hidden={hidden} unit="%" hours={hours} domain={[0, 100]} />
          </Section>
        </div>
      )}
      <div className="mt-5">
        <Section title="Alerts">
          {data?.alerts.length ? (
            <ul className="divide-y divide-line">
              {data.alerts.map((a, i) => (
                <li key={i} className="flex flex-wrap gap-x-4 gap-y-0.5 py-2">
                  <span className="w-36 shrink-0 text-muted">{a.time ? new Date(a.time * 1000).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) : ""}</span>
                  <span>{a.message.replace(/^Phone farm: /, "")}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-muted">No alerts. You'll see hot batteries and missing phones here, and on your phone if an alert webhook is set in Settings.</p>
          )}
        </Section>
      </div>
    </div>
  );
}
