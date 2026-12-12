import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api, phoneName, usePoll, type ActionResult, type MappingState, type Phone, type PhonesData, type PowerStatus } from "../api";
import { navigate } from "../App";
import HubPlug, { HubBanner } from "../components/HubPlug";
import StreamCanvas, { useTabVisible } from "../components/StreamCanvas";
import { useLiveTiles, type LiveTiles } from "../components/useLiveTiles";
import { canStream } from "../streamable";
import { browserEnv, streamSupport } from "../stream/player";
import { Battery, ConfirmButton, Dot, ErrorLine, Modal, Tape, Temp, stateColor, stateText, useAction, useToast } from "../components/ui";

/** The headline: one plain sentence about the lab, naming the phones that need attention. */
function StatusSentence({ data }: { data: PhonesData }) {
  const { summary: s, phones } = data;
  const hot = phones.filter((p) => p.state === "device" && p.temp_level === "hot");
  const warm = phones.filter((p) => p.state === "device" && p.temp_level === "warm");
  const allow = phones.filter((p) => p.state === "unauthorized");
  const gone = phones.filter((p) => p.state === "missing" || p.state === "offline" || p.state === "no-permissions");
  const parts: ReactNode[] = [];
  const list = (ps: Phone[]) =>
    ps.map((p, i) => (
      <span key={p.serial}>
        {i > 0 && (i === ps.length - 1 ? " and " : ", ")}
        <Tape phone={p} size="lg" />
      </span>
    ));
  if (hot.length) parts.push(<span key="hot">{list(hot)} {hot.length > 1 ? "are" : "is"} too hot. Unplug {hot.length > 1 ? "them" : "it"} to cool down.</span>);
  if (allow.length) parts.push(<span key="allow">{list(allow)} {allow.length > 1 ? "need" : "needs"} you to tap Allow on the phone.</span>);
  if (gone.length) parts.push(<span key="gone">{list(gone)} {gone.length > 1 ? "aren't" : "isn't"} connected.</span>);
  if (warm.length && !hot.length) parts.push(<span key="warm">{list(warm)} {warm.length > 1 ? "are" : "is"} running warm.</span>);

  const all = s.ready >= s.expected && !parts.length;
  return (
    <h1 className="max-w-[34ch] text-[1.65rem] leading-[1.35] font-semibold sm:text-[2.1rem]">
      {all ? `All ${s.ready} phones are ready.` : `${s.ready} of ${s.expected} phones ready.`}{" "}
      {parts.length ? (
        parts.map((p, i) => (
          <span key={i} className="text-ink/85">
            {p}{" "}
          </span>
        ))
      ) : s.hottest != null ? (
        <span className="text-muted">Hottest battery {s.hottest.toFixed(1)} °C.</span>
      ) : null}
    </h1>
  );
}

function PhoneTile({ phone, selected, onToggle, onLabel, tiles, stream }: { phone: Phone; selected: boolean; onToggle: () => void; onLabel: () => void; tiles: LiveTiles; stream: boolean }) {
  const stamp = tiles.stampFor(phone.serial);
  const live = tiles.live.has(phone.serial);
  const snap = `/api/phones/${encodeURIComponent(phone.serial)}/thumb.jpg?max_age=${Math.max(5, tiles.snapshotSeconds - 5)}&t=${stamp}`;
  const ready = phone.state === "device";
  const [imgOk, setImgOk] = useState(true);
  useEffect(() => setImgOk(true), [stamp]);
  return (
    <div className="flex w-full flex-col items-center">
      <div
        ref={tiles.tileRef(phone.serial)}
        onPointerEnter={() => stream && tiles.pin(phone.serial, true)}
        onPointerLeave={() => tiles.pin(phone.serial, false)}
        onFocus={() => stream && tiles.pin(phone.serial, true)}
        onBlur={() => tiles.pin(phone.serial, false)}
        className={`relative flex w-full max-w-[9.5rem] flex-col rounded-[1.1rem] border-[3px] bg-ink p-1.5 transition-shadow ${
          selected ? "border-cobalt shadow-[0_0_0_3px_rgb(36_83_200/0.25)]" : "border-ink"
        }`}
      >
        <div className="relative aspect-[9/19.5] overflow-hidden rounded-[0.7rem] bg-[#26354b]">
          {ready && (live || imgOk) ? (
            <button className="block size-full" onClick={() => navigate(`/screen/${encodeURIComponent(phone.serial)}`)} title={`Open ${phoneName(phone)}'s screen`}>
              {live ? (
                // Live video; the still thumbnail shows until it starts, and whenever it can't (too warm, no https).
                <StreamCanvas serial={phone.serial} profile="wall" quiet fit="cover" restartKey={phone.temp_level} poster={snap} onStats={(st) => tiles.report(phone.serial, st)} />
              ) : (
                <img src={snap} alt="" className="size-full object-cover" onError={() => setImgOk(false)} loading="lazy" />
              )}
            </button>
          ) : (
            <div className="flex size-full flex-col items-center justify-center gap-1 p-2 text-center text-[0.8rem] leading-snug text-white/75">
              <Dot color={stateColor(phone)} />
              <span className="font-medium text-white">{stateText(phone)}</span>
            </div>
          )}
          {phone.busy && <span className="absolute inset-x-0 bottom-0 bg-cobalt/90 py-0.5 text-center text-[0.75rem] font-semibold text-white">Running a job</span>}
        </div>
        <label className="absolute -top-2.5 -left-2.5 flex size-7 cursor-pointer items-center justify-center rounded-full border-2 border-line bg-white" title="Select">
          <input type="checkbox" className="size-4 accent-[var(--color-cobalt)]" checked={selected} onChange={onToggle} aria-label={`Select ${phoneName(phone)}`} />
        </label>
      </div>
      <button className="mt-2 max-w-full overflow-hidden" onClick={onLabel} title="Rename or set hub port">
        <Tape phone={phone} />
      </button>
      {ready && (
        <div className="mt-1.5 flex items-center gap-3 text-[0.9rem]">
          <Battery level={phone.battery} />
          <Temp value={phone.temp} level={phone.temp_level} />
        </div>
      )}
      <div className="mt-0.5 flex items-center gap-1.5 text-[0.85rem] text-muted">
        <Dot color={stateColor(phone)} className="size-2" />
        {stateText(phone)}
      </div>
    </div>
  );
}

/** The hub strip under the rack. Port numbers are real: they match the stickers on the hub. */
function Rack({ phones, selected, toggle, onLabel, tiles, stream }: { phones: Phone[]; selected: Set<string>; toggle: (s: string) => void; onLabel: (p: Phone) => void; tiles: LiveTiles; stream: boolean }) {
  return (
    <div className="rounded-xl border border-line bg-panel px-3 pt-6 pb-0 sm:px-5">
      <div className="grid grid-cols-2 gap-x-4 gap-y-6 pb-5 min-[520px]:grid-cols-3 sm:grid-cols-4 lg:grid-cols-5">
        {phones.map((p) => (
          <div key={p.serial} className="flex w-full flex-col items-center">
            <PhoneTile phone={p} selected={selected.has(p.serial)} onToggle={() => toggle(p.serial)} onLabel={() => onLabel(p)} tiles={tiles} stream={stream} />
            <div className="h-3" />
            <div className="mt-auto flex h-6 w-full max-w-[9.5rem] items-center justify-center rounded-t-md bg-[#c5ced7] font-cond text-[0.85rem] font-semibold text-ink/80" title="USB hub port">
              {p.port ? `Port ${p.port}` : "No port set"}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

function LabelDialog({ phone, onClose, onSaved }: { phone: Phone; onClose: () => void; onSaved: () => void }) {
  const [label, setLabel] = useState(phone.label || "");
  const [port, setPort] = useState(phone.port || "");
  const { busy, run } = useAction();
  return (
    <Modal title={`Name ${phoneName(phone)}`} onClose={onClose}>
      <p className="mb-4 text-muted">
        Serial {phone.serial}
        {phone.model ? `, ${phone.model}` : ""}
        {phone.android ? `, Android ${phone.android}` : ""}
      </p>
      <form
        className="grid gap-3"
        onSubmit={async (e) => {
          e.preventDefault();
          const r = await run("save", () => api(`/api/phones/${encodeURIComponent(phone.serial)}/label`, { method: "PUT", body: { label, port } }), () => "Saved.");
          if (r) onSaved();
        }}
      >
        <label className="grid gap-1">
          <span className="font-medium">Label</span>
          <input className="field" value={label} onChange={(e) => setLabel(e.target.value)} placeholder="PF-01" autoFocus />
        </label>
        <label className="grid gap-1">
          <span className="font-medium">Hub port</span>
          <input className="field" inputMode="numeric" value={port} onChange={(e) => setPort(e.target.value)} placeholder="1" />
        </label>
        <div className="mt-2 flex flex-wrap justify-between gap-2">
          {phone.label ? (
            <ConfirmButton
              label="Remove from the map"
              confirm="Remove"
              onConfirm={async () => {
                const r = await run("forget", () => api(`/api/phones/${encodeURIComponent(phone.serial)}/label`, { method: "DELETE" }), () => "Removed from phones.csv.");
                if (r) onSaved();
              }}
            />
          ) : (
            <span />
          )}
          <button className="btn primary" disabled={!!busy || !label.trim()}>
            Save
          </button>
        </div>
      </form>
    </Modal>
  );
}

function Results({ results, phones }: { results: ActionResult[]; phones: Phone[] }) {
  const name = (s: string) => phones.find((p) => p.serial === s) ?? { label: "", serial: s };
  return (
    <ul className="mt-3 grid gap-1.5">
      {results.map((r) => (
        <li key={r.serial} className="flex items-start gap-2">
          <Tape phone={name(r.serial)} size="sm" />
          <span className={r.ok ? "text-ok" : "text-hot"}>{r.message}</span>
        </li>
      ))}
    </ul>
  );
}

function InstallDialog({ targets, phones, onClose }: { targets: string[]; phones: Phone[]; onClose: () => void }) {
  const file = useRef<HTMLInputElement>(null);
  const [name, setName] = useState("");
  const [results, setResults] = useState<ActionResult[] | null>(null);
  const { busy, run } = useAction();
  const who = targets.length ? `${targets.length} selected phone${targets.length > 1 ? "s" : ""}` : "every ready phone";
  return (
    <Modal title="Install an app" onClose={onClose}>
      <p className="mb-4 text-muted">
        Installs an APK on {who}, replacing any older version and granting its permissions. Up to four phones install at a time.
      </p>
      <input ref={file} type="file" accept=".apk" className="field mb-4" onChange={(e) => setName(e.target.files?.[0]?.name ?? "")} />
      <button
        className="btn primary w-full"
        disabled={!name || !!busy}
        onClick={async () => {
          const f = file.current?.files?.[0];
          if (!f) return;
          const form = new FormData();
          form.append("file", f);
          form.append("serials", targets.join(","));
          const r = await run("install", () => api<{ results: ActionResult[]; message: string }>("/api/apk", { form }));
          if (r) setResults(r.results);
        }}
      >
        {busy ? `Installing ${name}` : name ? `Install ${name}` : "Choose an APK first"}
      </button>
      {results && <Results results={results} phones={phones} />}
    </Modal>
  );
}

function MappingDialog({ seen, onClose }: { seen: number; onClose: () => void }) {
  const [ports, setPorts] = useState(String(seen || 10));
  const [first, setFirst] = useState("1");
  const { data: st, setData, reload } = usePoll<MappingState>("/api/mapping", 900);
  const { busy, run } = useAction();
  const active = st && st.phase !== "idle";
  const close = async () => {
    if (st && (st.phase === "unplug" || st.phase === "replug" || st.phase === "review")) await api("/api/mapping/cancel", { method: "POST" }).catch(() => {});
    onClose();
  };
  const range = st?.first && st?.last ? Array.from({ length: st.last - st.first + 1 }, (_, i) => st.first! + i) : [];
  const done = new Map((st?.assignments ?? []).map((a) => [a.port, a]));

  return (
    <Modal title="Map hub ports" onClose={close} wide>
      {!active ? (
        <>
          <p className="mb-4 max-w-[62ch]">
            This matches each phone to the hub port it's plugged into, so <span className="tape text-[0.9rem]">PF-03</span> is always the phone in port 3. You'll unplug one cable at a time, in port order, and plug it straight back in.
          </p>
          <div className="mb-5 grid max-w-sm grid-cols-2 gap-3">
            <label className="grid gap-1">
              <span className="font-medium">Ports to map</span>
              <input className="field" inputMode="numeric" value={ports} onChange={(e) => setPorts(e.target.value)} />
            </label>
            <label className="grid gap-1">
              <span className="font-medium">Start at port</span>
              <input className="field" inputMode="numeric" value={first} onChange={(e) => setFirst(e.target.value)} />
            </label>
          </div>
          <button
            className="btn primary"
            disabled={!!busy}
            onClick={async () => {
              const r = await run("start", () => api<MappingState>("/api/mapping/start", { body: { ports: Number(ports) || null, first: Number(first) || 1 } }), () => undefined);
              if (r) setData(r);
            }}
          >
            Start mapping
          </button>
        </>
      ) : (
        <>
          <p className={`mb-4 text-[1.35rem] leading-snug font-semibold ${st.phase === "saved" ? "text-ok" : ""}`} aria-live="polite">
            {st.message}
          </p>
          <ol className="mb-5 flex flex-wrap gap-2" aria-label="Hub ports">
            {range.map((n) => {
              const a = done.get(n);
              const current = n === st.port && (st.phase === "unplug" || st.phase === "replug");
              return (
                <li
                  key={n}
                  className={`flex min-w-[4.6rem] flex-col items-center rounded-md border-2 px-2 py-1.5 ${
                    current ? "border-cobalt bg-white" : a ? "border-ok/40 bg-ok/10" : "border-line bg-white/60"
                  }`}
                >
                  <span className="font-cond text-[0.85rem] font-semibold text-muted">Port {n}</span>
                  {a ? <span className="tape text-[0.85rem]">{a.label}</span> : <span className="text-[0.85rem] text-muted">{current ? (st.phase === "replug" ? "Plug in" : "Unplug") : "Waiting"}</span>}
                </li>
              );
            })}
          </ol>
          {!!st.assignments?.length && (
            <table className="mb-5 w-full text-left text-[0.95rem]">
              <thead className="text-muted">
                <tr>
                  <th className="py-1 font-medium">Port</th>
                  <th className="py-1 font-medium">Label</th>
                  <th className="py-1 font-medium">Serial</th>
                </tr>
              </thead>
              <tbody>
                {st.assignments.map((a) => (
                  <tr key={a.port} className="border-t border-line">
                    <td className="py-1.5 reading">{a.port}</td>
                    <td className="py-1.5">
                      <span className="tape text-[0.85rem]">{a.label}</span>
                    </td>
                    <td className="py-1.5">{a.serial}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <div className="flex flex-wrap gap-2">
            {(st.phase === "unplug" || st.phase === "replug") && (
              <button className="btn" onClick={() => run("skip", () => api<MappingState>("/api/mapping/skip", { method: "POST" }), () => undefined).then(() => reload())}>
                Skip this port
              </button>
            )}
            {(st.phase === "review" || ((st.phase === "unplug" || st.phase === "replug") && !!st.assignments?.length)) && (
              <button className="btn primary" disabled={!!busy} onClick={() => run("save", () => api<MappingState>("/api/mapping/save", { method: "POST" }), (r) => r.message).then(() => reload())}>
                Save to phones.csv
              </button>
            )}
            {st.phase === "saved" ? (
              <button className="btn primary" onClick={onClose}>
                Done
              </button>
            ) : (
              <button className="btn" onClick={close}>
                Cancel
              </button>
            )}
          </div>
        </>
      )}
    </Modal>
  );
}

const ACTIONS: { key: string; label: string; confirm?: string; hint: string }[] = [
  { key: "wake", label: "Wake", hint: "Turn the screens on" },
  { key: "screenshot", label: "Refresh screens", hint: "Take a fresh picture of each screen" },
  { key: "home", label: "Home", hint: "Go to the home screen" },
  { key: "configure", label: "Apply lab settings", hint: "No animations, low brightness, dark mode (guide 7.2)" },
  { key: "reboot", label: "Reboot", confirm: "Reboot now", hint: "Restart the phones" },
];

export default function PhonesPage() {
  const { data, error, reload } = usePoll<PhonesData>("/api/phones", 3000);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [labelFor, setLabelFor] = useState<Phone | null>(null);
  const [dialog, setDialog] = useState<"" | "install" | "map">("");
  const [results, setResults] = useState<ActionResult[] | null>(null);
  const { busy, run } = useAction();
  const toast = useToast();
  const power = usePoll<PowerStatus>("/api/power", 15000);
  const [wallPaused, setWallPaused] = useState(false);
  const visible = useTabVisible();
  const support = useMemo(() => streamSupport(browserEnv()), []);
  // Live video on the tiles; they let go of the phones while the tab is hidden or the wall is paused.
  const stream = support.ok && visible && !wallPaused;

  const phones = data?.phones ?? [];
  const ready = useMemo(() => phones.filter((p) => p.state === "device").map((p) => p.serial), [phones]);
  const tiles = useLiveTiles(useMemo(() => phones.filter(canStream).map((p) => p.serial), [phones]), { enabled: stream });
  const gone = phones.filter((p) => p.state === "offline" || p.state === "missing").length;
  const sel = [...selected].filter((s) => phones.some((p) => p.serial === s));
  const toggle = (s: string) =>
    setSelected((cur) => {
      const n = new Set(cur);
      if (n.has(s)) n.delete(s);
      else n.add(s);
      return n;
    });

  async function act(key: string) {
    const label = ACTIONS.find((a) => a.key === key)?.label ?? key;
    const r = await run(key, () => api<{ results: ActionResult[]; message: string }>("/api/phones/actions", { body: { action: key, serials: sel } }), (r) =>
      r.results.every((x) => x.ok) ? `${label}: done on ${r.results.length} phone${r.results.length > 1 ? "s" : ""}.` : undefined,
    );
    if (r && !r.results.every((x) => x.ok)) {
      setResults(r.results);
      toast(r.message, "error");
    }
    if (key === "screenshot") tiles.refreshSnapshots();
    reload();
  }

  return (
    <div>
      <div className="mb-6 flex flex-wrap items-start justify-between gap-4">
        {data ? <StatusSentence data={data} /> : <h1 className="text-[2rem] font-semibold">Phones</h1>}
        <div className="flex flex-wrap items-center gap-2">
          <HubPlug power={power} />
          <button className="btn" disabled={!support.ok} title={support.ok ? "Stop the live video; still pictures stay" : support.message} onClick={() => setWallPaused((p) => !p)}>
            {wallPaused ? "Resume live wall" : "Pause live wall"}
          </button>
          <button className="btn" onClick={() => setDialog("map")}>
            Map hub ports
          </button>
          <button className="btn" onClick={() => setDialog("install")}>
            Install an app
          </button>
        </div>
      </div>
      <ErrorLine text={error} />

      <div className="sticky top-0 z-20 -mx-4 mb-4 flex flex-wrap items-center gap-2 border-b border-line bg-bench/95 px-4 py-2.5 backdrop-blur sm:-mx-6 sm:px-6">
        <span className="mr-1 font-medium">{sel.length ? `${sel.length} selected` : "Select phones to act on them"}</span>
        {sel.length ? (
          <button className="btn small" onClick={() => setSelected(new Set())}>
            Clear
          </button>
        ) : (
          <button className="btn small" disabled={!ready.length} onClick={() => setSelected(new Set(ready))}>
            Select all ready
          </button>
        )}
        <span className="mx-1 hidden h-6 w-px bg-line sm:block" />
        {/* On a phone the actions only appear once something is selected, to save space. */}
        <span className={`flex-wrap items-center gap-2 ${sel.length ? "flex" : "hidden sm:flex"}`}>
        {ACTIONS.map((a) =>
          a.confirm ? (
            <ConfirmButton key={a.key} label={a.label} confirm={a.confirm} disabled={!sel.length || !!busy} onConfirm={() => act(a.key)} className="small" />
          ) : (
            <button key={a.key} className="btn small" title={a.hint} disabled={!sel.length || !!busy} onClick={() => act(a.key)}>
              {busy === a.key ? `${a.label}…` : a.label}
            </button>
          ),
        )}
        </span>
        <button className={`btn small primary ${sel.length ? "" : "hidden sm:inline-flex"}`} disabled={!sel.length} onClick={() => navigate(`/jobs?phones=${sel.map(encodeURIComponent).join(",")}`)}>
          Run a job
        </button>
      </div>

      {results && (
        <div className="mb-4 rounded-lg border border-line bg-panel p-4">
          <div className="flex items-center justify-between">
            <h2 className="font-semibold">Last action</h2>
            <button className="btn small" onClick={() => setResults(null)}>
              Hide
            </button>
          </div>
          <Results results={results} phones={phones} />
        </div>
      )}

      <HubBanner offline={gone} power={power} />
      {!support.ok && <p className="mb-4 max-w-[75ch] text-muted">The wall shows still pictures that refresh every {tiles.snapshotSeconds} seconds. {support.message}</p>}

      {data && !phones.length ? (
        <div className="rounded-xl border border-dashed border-line bg-panel p-8 text-center">
          <p className="text-lg font-semibold">No phones found.</p>
          <p className="mx-auto mt-1 max-w-[52ch] text-muted">
            Plug the hub into the host, turn on USB debugging on each phone and tap Allow when it asks. Phones appear here within a few seconds.
          </p>
        </div>
      ) : (
        <Rack phones={phones} selected={selected} toggle={toggle} onLabel={setLabelFor} tiles={tiles} stream={stream} />
      )}

      {phones.some((p) => p.hint) && (
        <div className="mt-6">
          <h2 className="mb-2 text-lg font-semibold">What to fix</h2>
          <ul className="grid gap-2">
            {phones
              .filter((p) => p.hint)
              .map((p) => (
                <li key={p.serial} className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-md bg-panel px-3 py-2">
                  <Tape phone={p} size="sm" />
                  <span className="font-medium">{stateText(p)}</span>
                  <span className="text-muted">{p.hint}</span>
                </li>
              ))}
          </ul>
        </div>
      )}

      {labelFor && (
        <LabelDialog
          phone={labelFor}
          onClose={() => setLabelFor(null)}
          onSaved={() => {
            setLabelFor(null);
            reload();
          }}
        />
      )}
      {dialog === "install" && <InstallDialog targets={sel} phones={phones} onClose={() => setDialog("")} />}
      {dialog === "map" && (
        <MappingDialog
          seen={data?.summary.seen ?? 10}
          onClose={() => {
            setDialog("");
            reload();
          }}
        />
      )}
    </div>
  );
}
