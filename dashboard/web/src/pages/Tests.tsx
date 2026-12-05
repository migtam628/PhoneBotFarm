import { useRef, useState, type ReactNode } from "react";
import { navigate } from "../App";
import {
  ago,
  api,
  duration,
  usePoll,
  type PhonesData,
  type RunPhone,
  type RunPhoneStatus,
  type RunStatus,
  type TestFlow,
  type TestRun,
  type TestsData,
} from "../api";
import {
  ConfirmButton,
  Dot,
  ErrorLine,
  Modal,
  PageHead,
  Section,
  Tape,
  useAction,
} from "../components/ui";

const RUN: Record<RunStatus, { text: string; color: string }> = {
  running: { text: "Running", color: "var(--color-cobalt)" },
  passed: { text: "Passed", color: "var(--color-ok)" },
  failed: { text: "Failed", color: "var(--color-hot)" },
  error: { text: "Couldn't run", color: "var(--color-warn)" },
  stopped: { text: "Stopped", color: "var(--color-gone)" },
  interrupted: { text: "Cut off by a restart", color: "var(--color-warn)" },
};

const PHONE: Record<RunPhoneStatus, { text: string; color: string }> = {
  queued: { text: "Waiting its turn", color: "var(--color-gone)" },
  updating: {
    text: "Installing the newest build",
    color: "var(--color-cobalt)",
  },
  running: { text: "Running", color: "var(--color-cobalt)" },
  passed: RUN.passed,
  failed: RUN.failed,
  error: RUN.error,
  stopped: RUN.stopped,
  interrupted: RUN.interrupted,
};

const when = (ts: number) =>
  new Date(ts * 1000).toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });

const fileUrl = (run: string, serial: string, rel: string) =>
  `/api/tests/runs/${run}/files/${encodeURIComponent(serial)}/${rel.split("/").map(encodeURIComponent).join("/")}`;

function Check({
  checked,
  onChange,
  children,
  disabled,
}: {
  checked: boolean;
  onChange: (v: boolean) => void;
  children: ReactNode;
  disabled?: boolean;
}) {
  return (
    <label
      className={`flex cursor-pointer items-start gap-2 ${disabled ? "opacity-50" : ""}`}
    >
      <input
        type="checkbox"
        className="mt-1 accent-[var(--color-cobalt)]"
        checked={checked}
        disabled={disabled}
        onChange={(e) => onChange(e.target.checked)}
      />
      <span>{children}</span>
    </label>
  );
}

function FlowRow({
  flow,
  picked,
  onPick,
  onView,
  onDelete,
  busy,
}: {
  flow: TestFlow;
  picked: boolean;
  onPick: (v: boolean) => void;
  onView: () => void;
  onDelete: () => void;
  busy: boolean;
}) {
  return (
    <li className="flex flex-wrap items-start justify-between gap-2 border-b border-line/60 py-2 last:border-0">
      <Check checked={picked} onChange={onPick}>
        <span className="font-medium">{flow.name}</span>{" "}
        <span className="text-muted">{flow.file}</span>
        <span className="mt-0.5 flex flex-wrap gap-1.5 text-[0.85rem] text-muted">
          {flow.app_id && <span>{flow.app_id}</span>}
          {flow.tags.map((t) => (
            <span key={t} className="rounded border border-line px-1.5">
              {t}
            </span>
          ))}
        </span>
      </Check>
      <span className="flex gap-2">
        <button className="btn small" onClick={onView}>
          View
        </button>
        <ConfirmButton
          className="small"
          label="Delete"
          confirm="Delete flow"
          disabled={busy}
          onConfirm={onDelete}
        />
      </span>
    </li>
  );
}

function parseEnv(text: string): Record<string, string> {
  const env: Record<string, string> = {};
  for (const line of text.split("\n")) {
    const s = line.trim();
    if (!s || s.startsWith("#")) continue;
    const i = s.indexOf("=");
    if (i < 1) throw new Error(`"${s}" isn't NAME=value.`);
    env[s.slice(0, i).trim()] = s.slice(i + 1).trim();
  }
  return env;
}

function RunForm({
  data,
  onStarted,
  onChanged,
}: {
  data: TestsData;
  onStarted: (id: string) => void;
  onChanged: () => void;
}) {
  const { busy, run } = useAction();
  const phones = usePoll<PhonesData>("/api/phones", 5000).data?.phones ?? [];
  const [flows, setFlows] = useState<Set<string> | null>(null); // null: every flow
  const [chosen, setChosen] = useState<Set<string> | null>(null); // null: every ready, free phone
  const [tags, setTags] = useState("");
  const [opts, setOpts] = useState({
    update_apps: true,
    video: true,
    logcat: true,
  });
  const [envText, setEnvText] = useState("");
  const [viewing, setViewing] = useState<{ name: string; text: string } | null>(
    null,
  );
  const file = useRef<HTMLInputElement>(null);

  const ready = phones.filter((p) => p.state === "device");
  const free = ready.filter((p) => !p.busy);
  const pickedFlows = flows ?? new Set(data.flows.map((f) => f.file));
  const pickedPhones = chosen ?? new Set(free.map((p) => p.serial));
  const tagList = tags
    .split(",")
    .map((t) => t.trim())
    .filter(Boolean);
  const willRun = data.flows.filter(
    (f) =>
      pickedFlows.has(f.file) &&
      (!tagList.length || f.tags.some((t) => tagList.includes(t))),
  );
  const nPhones = [...pickedPhones].filter((s) =>
    free.some((p) => p.serial === s),
  ).length;

  const toggle = (set: Set<string>, key: string, on: boolean) => {
    const next = new Set(set);
    if (on) next.add(key);
    else next.delete(key);
    return next;
  };

  const upload = async (f: File) => {
    const form = new FormData();
    form.append("file", f);
    await run("upload", () =>
      api<{ message: string }>("/api/tests/flows", { form }),
    );
    if (file.current) file.current.value = "";
    setFlows(null);
    onChanged();
  };

  const start = async () => {
    let env: Record<string, string>;
    try {
      env = parseEnv(envText);
    } catch (e) {
      await run("start", () => Promise.reject(e));
      return;
    }
    const body = {
      flows: willRun.map((f) => f.file),
      serials: [...pickedPhones],
      env,
      tags,
      ...opts,
    };
    const r = await run("start", () =>
      api<{ id: string; message: string }>("/api/tests/runs", { body }),
    );
    if (r) onStarted(r.id);
  };

  return (
    <Section
      title="Run tests"
      aside={
        <>
          <input
            ref={file}
            type="file"
            accept=".yaml,.yml,.zip"
            className="hidden"
            onChange={(e) => e.target.files?.[0] && upload(e.target.files[0])}
          />
          <button
            className="btn small"
            disabled={busy === "upload"}
            onClick={() => file.current?.click()}
          >
            {busy === "upload" ? "Uploading…" : "Upload flows"}
          </button>
        </>
      }
    >
      {!data.maestro.installed && (
        <p className="mb-4 rounded-md border border-warn/40 bg-white px-3 py-2 text-[0.95rem]">
          <strong className="font-semibold">
            Maestro isn't installed on the host.
          </strong>{" "}
          Run the installer again; it adds Java and Maestro. Until then you can
          upload flows but not run them.
        </p>
      )}
      <div className="mb-1 flex items-center justify-between">
        <span className="font-medium">Flows</span>
        {data.flows.length > 1 && (
          <span className="flex gap-2">
            <button className="btn small" onClick={() => setFlows(null)}>
              All
            </button>
            <button className="btn small" onClick={() => setFlows(new Set())}>
              None
            </button>
          </span>
        )}
      </div>
      {data.flows.length ? (
        <ul className="mb-4">
          {data.flows.map((f) => (
            <FlowRow
              key={f.file}
              flow={f}
              busy={!!busy}
              picked={pickedFlows.has(f.file)}
              onPick={(v) => setFlows(toggle(pickedFlows, f.file, v))}
              onView={async () => {
                const r = await fetch(
                  `/api/tests/flows/${encodeURIComponent(f.file)}`,
                  { credentials: "same-origin" },
                );
                setViewing({
                  name: f.file,
                  text: r.ok ? await r.text() : "Couldn't open this flow.",
                });
              }}
              onDelete={async () => {
                await run("delete", () =>
                  api(`/api/tests/flows/${encodeURIComponent(f.file)}`, {
                    method: "DELETE",
                  }),
                );
                onChanged();
              }}
            />
          ))}
        </ul>
      ) : (
        <p className="mb-4 text-muted">
          No flows yet. Upload a Maestro flow (.yaml) or a .zip of your flows
          folder, or copy them to <code>{data.flows_dir}</code> on the host.
        </p>
      )}

      <label className="mb-4 grid gap-1">
        <span className="font-medium">Only flows tagged</span>
        <input
          className="field"
          value={tags}
          onChange={(e) => setTags(e.target.value)}
          placeholder="Optional, for example smoke or smoke,login"
        />
      </label>

      <div className="mb-1 flex items-center justify-between">
        <span className="font-medium">Phones</span>
        <span className="flex gap-2">
          <button className="btn small" onClick={() => setChosen(null)}>
            All free
          </button>
          <button className="btn small" onClick={() => setChosen(new Set())}>
            None
          </button>
        </span>
      </div>
      <div className="mb-4 flex flex-wrap gap-2">
        {ready.map((p) => (
          <label
            key={p.serial}
            className={`flex cursor-pointer items-center gap-2 rounded-md border-2 px-2 py-1 ${pickedPhones.has(p.serial) && !p.busy ? "border-cobalt bg-white" : "border-line"} ${p.busy ? "opacity-50" : ""}`}
            title={
              p.busy
                ? "Busy with a job, an install or another test run"
                : undefined
            }
          >
            <input
              type="checkbox"
              className="accent-[var(--color-cobalt)]"
              checked={pickedPhones.has(p.serial) && !p.busy}
              disabled={p.busy}
              onChange={(e) =>
                setChosen(toggle(pickedPhones, p.serial, e.target.checked))
              }
            />
            <Tape phone={p} size="sm" />
          </label>
        ))}
        {!ready.length && <p className="text-muted">No phones are ready.</p>}
      </div>

      <fieldset className="mb-4 grid gap-1.5">
        <legend className="mb-1 font-medium">Options</legend>
        <Check
          checked={opts.update_apps}
          onChange={(v) => setOpts({ ...opts, update_apps: v })}
        >
          Install the newest build of the app first{" "}
          <span className="text-muted">
            (the apps on the Apps page that the flows test)
          </span>
        </Check>
        <Check
          checked={opts.video}
          onChange={(v) => setOpts({ ...opts, video: v })}
        >
          Record the screen{" "}
          <span className="text-muted">
            (the video is kept only when a flow fails)
          </span>
        </Check>
        <Check
          checked={opts.logcat}
          onChange={(v) => setOpts({ ...opts, logcat: v })}
        >
          Save each phone's log (logcat)
        </Check>
      </fieldset>

      <details className="mb-4">
        <summary className="cursor-pointer font-medium">
          Variables for the flows
        </summary>
        <textarea
          className="field mt-2 min-h-24 font-mono text-[0.9rem]"
          value={envText}
          onChange={(e) => setEnvText(e.target.value)}
          placeholder={
            "One per line, NAME=value. Flows read them as ${NAME}.\nTEST_EMAIL=qa@example.com"
          }
          spellCheck={false}
        />
        <span className="text-[0.875rem] text-muted">
          Variables are passed to this run only and aren't saved.
        </span>
      </details>

      <button
        className="btn primary"
        disabled={
          !!busy || !data.maestro.installed || !willRun.length || !nPhones
        }
        onClick={start}
      >
        {busy === "start"
          ? "Starting…"
          : `Run ${willRun.length} flow${willRun.length === 1 ? "" : "s"} on ${nPhones} phone${nPhones === 1 ? "" : "s"}`}
      </button>

      {viewing && (
        <Modal title={viewing.name} onClose={() => setViewing(null)} wide>
          <pre className="max-h-[60vh] overflow-auto rounded-md bg-ink p-3 text-[0.85rem] text-white">
            {viewing.text}
          </pre>
        </Modal>
      )}
    </Section>
  );
}

function SettingsBox({
  data,
  onChanged,
}: {
  data: TestsData;
  onChanged: () => void;
}) {
  const { busy, run } = useAction();
  const [parallel, setParallel] = useState(String(data.settings.parallel));
  const [timeout, setTimeoutMin] = useState(
    String(data.settings.timeout_minutes),
  );
  return (
    <Section title="Run settings">
      <div className="grid items-start gap-3 sm:grid-cols-2">
        <label className="grid gap-1">
          <span className="font-medium">Phones at a time</span>
          <input
            className="field"
            type="number"
            min={1}
            max={10}
            value={parallel}
            onChange={(e) => setParallel(e.target.value)}
          />
          <span className="text-[0.875rem] text-muted">
            Each phone runs its own Maestro, about 0.5 GB of memory each.
          </span>
        </label>
        <label className="grid gap-1">
          <span className="font-medium">Time limit per phone (minutes)</span>
          <input
            className="field"
            type="number"
            min={5}
            max={240}
            value={timeout}
            onChange={(e) => setTimeoutMin(e.target.value)}
          />
        </label>
      </div>
      <button
        className="btn mt-3"
        disabled={!!busy}
        onClick={async () => {
          await run(
            "save",
            () =>
              api("/api/tests/settings", {
                method: "PUT",
                body: {
                  parallel: Number(parallel),
                  timeout_minutes: Number(timeout),
                },
              }),
            () => "Saved.",
          );
          onChanged();
        }}
      >
        Save
      </button>
    </Section>
  );
}

function RunsList({ data }: { data: TestsData }) {
  if (!data.runs.length) return <p className="text-muted">No runs yet.</p>;
  return (
    <ul>
      {data.runs.map((r) => (
        <li key={r.id} className="border-b border-line/60 last:border-0">
          <a
            href={`/tests/${r.id}`}
            onClick={(e) => {
              if (e.metaKey || e.ctrlKey) return;
              e.preventDefault();
              navigate(`/tests/${r.id}`);
            }}
            className="grid gap-0.5 py-2.5 hover:bg-white"
          >
            <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
              <span className="inline-flex items-center gap-2 font-medium">
                <Dot color={RUN[r.status].color} />
                {RUN[r.status].text}
              </span>
              <span className="text-muted">{when(r.started)}</span>
              {r.trigger !== "manual" && (
                <span className="rounded border border-line px-1.5 text-[0.85rem] text-muted">
                  {r.trigger}
                </span>
              )}
            </span>
            <span className="text-[0.95rem] text-muted">
              {r.status === "running"
                ? `${r.flows.length} flow${r.flows.length === 1 ? "" : "s"} on ${r.phones} phone${r.phones === 1 ? "" : "s"}`
                : (r.message ?? "")}
            </span>
          </a>
        </li>
      ))}
    </ul>
  );
}

function Overview() {
  const { data, error, reload } = usePoll<TestsData>("/api/tests", 4000);
  return (
    <div>
      <PageHead title="UI tests" />
      <ErrorLine text={error} />
      {data && (
        <div className="grid gap-5 lg:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)]">
          <div className="grid content-start gap-5">
            <RunForm
              data={data}
              onStarted={(id) => navigate(`/tests/${id}`)}
              onChanged={reload}
            />
            <SettingsBox
              key={`${data.settings.parallel}-${data.settings.timeout_minutes}`}
              data={data}
              onChanged={reload}
            />
          </div>
          <Section title="Runs">
            <RunsList data={data} />
          </Section>
        </div>
      )}
    </div>
  );
}

function Cell({ status, title }: { status?: string; title: string }) {
  const look: Record<string, [string, string]> = {
    passed: ["✓", "bg-ok text-white"],
    failed: ["✗", "bg-hot text-white"],
    skipped: ["–", "bg-white text-muted"],
  };
  const [mark, cls] = look[status ?? ""] ?? ["", "bg-white"];
  return (
    <span
      title={title}
      className={`inline-flex size-7 items-center justify-center rounded border border-line font-semibold ${cls}`}
    >
      {mark}
    </span>
  );
}

function Matrix({ run }: { run: TestRun }) {
  const serials = Object.keys(run.phones);
  const names: string[] = [];
  for (const p of Object.values(run.phones))
    for (const f of p.flows) if (!names.includes(f.name)) names.push(f.name);
  if (!names.length) return null;
  return (
    <div className="overflow-x-auto">
      <table className="text-left text-[0.95rem]">
        <thead>
          <tr>
            <th className="py-1.5 pr-3 font-medium text-muted">Flow</th>
            {serials.map((s) => (
              <th key={s} className="px-1 py-1.5 text-center">
                <Tape
                  phone={{ label: run.phones[s].label, serial: s }}
                  size="sm"
                />
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {names.map((n) => (
            <tr key={n} className="border-t border-line/60">
              <th
                scope="row"
                className="max-w-56 truncate py-1 pr-3 font-normal"
              >
                {n}
              </th>
              {serials.map((s) => {
                const f = run.phones[s].flows.find((x) => x.name === n);
                const label = run.phones[s].label || s;
                return (
                  <td key={s} className="px-1 py-1 text-center">
                    <Cell
                      status={f?.status}
                      title={
                        f
                          ? `${n} on ${label}: ${f.status}${f.message ? ` (${f.message})` : ""}`
                          : `${n} on ${label}: no result`
                      }
                    />
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function PhoneResult({
  run,
  serial,
  phone,
}: {
  run: TestRun;
  serial: string;
  phone: RunPhone;
}) {
  const s = PHONE[phone.status];
  const bad = phone.status === "failed" || phone.status === "error";
  const f = phone.files ?? {};
  const links = [
    f.log && { href: fileUrl(run.id, serial, f.log), text: "Maestro output" },
    f.logcat && { href: fileUrl(run.id, serial, f.logcat), text: "Phone log" },
    f.report && {
      href: fileUrl(run.id, serial, f.report),
      text: "Report (JUnit)",
    },
  ].filter(Boolean) as { href: string; text: string }[];
  return (
    <details
      open={bad}
      className="group border-b border-line/60 py-2.5 last:border-0"
    >
      <summary className="flex cursor-pointer list-none flex-wrap items-center gap-x-3 gap-y-1 [&::-webkit-details-marker]:hidden">
        <svg
          width="12"
          height="12"
          viewBox="0 0 12 12"
          className="text-muted transition-transform group-open:rotate-90"
          aria-hidden
        >
          <path
            d="M4 2.5 7.5 6 4 9.5"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.6"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </svg>
        <Tape phone={{ label: phone.label, serial }} size="sm" />
        <span className="inline-flex items-center gap-2 font-medium">
          <Dot color={s.color} />
          {s.text}
        </span>
        {phone.started && phone.ended && (
          <span className="text-muted">
            {duration(phone.ended - phone.started)}
          </span>
        )}
        {Object.entries(phone.apps).map(([pkg, v]) => (
          <span key={pkg} className="text-[0.9rem] text-muted" title={pkg}>
            {v}
          </span>
        ))}
      </summary>
      <div className="mt-2 grid gap-3 pl-1">
        {phone.message && (
          <pre className="overflow-x-auto rounded-md border border-hot/30 bg-hot/10 p-2 text-[0.85rem] whitespace-pre-wrap text-hot">
            {phone.message}
          </pre>
        )}
        {!!phone.flows.length && (
          <ul className="grid gap-1">
            {phone.flows.map((x) => (
              <li key={x.name}>
                <span className="inline-flex items-center gap-2">
                  <Dot
                    color={
                      x.status === "passed"
                        ? "var(--color-ok)"
                        : x.status === "failed"
                          ? "var(--color-hot)"
                          : "var(--color-gone)"
                    }
                  />
                  <span className="font-medium">{x.name}</span>
                  <span className="text-muted">{x.time} s</span>
                </span>
                {x.message && (
                  <p className="ml-5 text-[0.9rem] text-hot">{x.message}</p>
                )}
              </li>
            ))}
          </ul>
        )}
        {!!f.videos?.length && (
          <div className="flex flex-wrap gap-2">
            {f.videos.map((v) => (
              <video
                key={v}
                controls
                preload="metadata"
                className="h-[420px] max-w-full rounded-md bg-ink"
                src={`${fileUrl(run.id, serial, v)}#t=0.1`}
              />
            ))}
          </div>
        )}
        {!!f.shots?.length && (
          <div className="flex flex-wrap gap-2">
            {f.shots.map((p) => (
              <a
                key={p}
                href={fileUrl(run.id, serial, p)}
                target="_blank"
                rel="noreferrer"
                title={p.split("/").pop()}
              >
                <img
                  src={fileUrl(run.id, serial, p)}
                  alt={`Screenshot: ${p.split("/").pop()}`}
                  loading="lazy"
                  className="h-40 rounded border border-line bg-white"
                />
              </a>
            ))}
          </div>
        )}
        {!!links.length && (
          <p className="flex flex-wrap gap-3">
            {links.map((l) => (
              <a
                key={l.href}
                href={l.href}
                target="_blank"
                rel="noreferrer"
                className="font-medium text-cobalt underline-offset-2 hover:underline"
              >
                {l.text}
              </a>
            ))}
          </p>
        )}
      </div>
    </details>
  );
}

function RunPage({ id }: { id: string }) {
  const [fast, setFast] = useState(true);
  const {
    data: run,
    error,
    reload,
  } = usePoll<TestRun>(`/api/tests/runs/${id}`, fast ? 2000 : 30000);
  const { busy, run: act } = useAction();
  if (run && fast && run.status !== "running") setFast(false);
  const back = (
    <button className="btn" onClick={() => navigate("/tests")}>
      All runs
    </button>
  );
  if (!run)
    return (
      <div>
        <PageHead title="Test run">{back}</PageHead>
        <ErrorLine text={error} />
      </div>
    );
  const st = RUN[run.status];
  const opts = [
    run.options.update_apps && "newest build installed first",
    run.options.video && "screen recorded",
    run.options.logcat && "phone log saved",
  ]
    .filter(Boolean)
    .join(", ");
  return (
    <div>
      <PageHead title={`Test run, ${when(run.started)}`}>
        {run.status === "running" && (
          <ConfirmButton
            label="Stop"
            confirm="Stop the run"
            disabled={!!busy}
            onConfirm={async () => {
              await act("stop", () =>
                api(`/api/tests/runs/${id}/stop`, { method: "POST" }),
              );
              reload();
            }}
          />
        )}
        {back}
      </PageHead>
      <ErrorLine text={error} />
      <div className="grid grid-cols-[minmax(0,1fr)] gap-5">
        <Section title="Summary">
          <p className="mb-1 inline-flex items-center gap-2 text-lg font-semibold">
            <Dot color={st.color} />
            {st.text}
          </p>
          {run.message && <p className="mb-2">{run.message}</p>}
          <dl className="grid gap-x-4 gap-y-1 text-[0.95rem] sm:grid-cols-[max-content_1fr]">
            <dt className="text-muted">Flows</dt>
            <dd>{run.flows.join(", ")}</dd>
            {run.tags && (
              <>
                <dt className="text-muted">Tags</dt>
                <dd>{run.tags}</dd>
              </>
            )}
            {run.tested && (
              <>
                <dt className="text-muted">App tested</dt>
                <dd>{run.tested}</dd>
              </>
            )}
            <dt className="text-muted">Started</dt>
            <dd>
              {ago(run.started)}
              {run.trigger !== "manual" && ` by the ${run.trigger} schedule`}
              {run.ended && `, took ${duration(run.ended - run.started)}`}
            </dd>
            {opts && (
              <>
                <dt className="text-muted">Options</dt>
                <dd>{opts}</dd>
              </>
            )}
            {!!run.env_keys.length && (
              <>
                <dt className="text-muted">Variables</dt>
                <dd>{run.env_keys.join(", ")}</dd>
              </>
            )}
          </dl>
        </Section>
        {Object.values(run.phones).some((p) => p.flows.length) && (
          <Section title="Results">
            <Matrix run={run} />
          </Section>
        )}
        <Section title="Phones">
          {/* Phones with a problem first, so the failures are what you see */}
          {Object.entries(run.phones)
            .sort(
              ([, a], [, b]) =>
                Number(["failed", "error"].includes(b.status)) -
                Number(["failed", "error"].includes(a.status)),
            )
            .map(([serial, p]) => (
              <PhoneResult key={serial} run={run} serial={serial} phone={p} />
            ))}
        </Section>
      </div>
    </div>
  );
}

export default function TestsPage({ runId }: { runId: string }) {
  return runId ? <RunPage key={runId} id={runId} /> : <Overview />;
}
