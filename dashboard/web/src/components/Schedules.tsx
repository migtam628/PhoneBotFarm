import { useState } from "react";
import { navigate } from "../App";
import {
  api,
  usePoll,
  type PhonesData,
  type Schedule,
  type ScheduleKind,
  type ScheduleLast,
  type Script,
  type TestFlow,
} from "../api";
import {
  Check,
  ConfirmButton,
  Dot,
  Modal,
  Section,
  Tape,
  parseEnv,
  useAction,
} from "./ui";

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

const LAST: Record<ScheduleLast["status"], { text: string; color: string }> = {
  starting: { text: "Starting", color: "var(--color-cobalt)" },
  running: { text: "Running", color: "var(--color-cobalt)" },
  passed: { text: "Passed", color: "var(--color-ok)" },
  failed: { text: "Failed", color: "var(--color-hot)" },
  error: { text: "Didn't run", color: "var(--color-warn)" },
  stopped: { text: "Stopped", color: "var(--color-gone)" },
  interrupted: { text: "Cut off by a restart", color: "var(--color-warn)" },
};

const at = (ts: number) =>
  new Date(ts * 1000).toLocaleString(undefined, {
    weekday: "short",
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });

const browserTz = () => {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  } catch {
    return "UTC";
  }
};

const allZones = (): string[] => {
  const intl = Intl as unknown as {
    supportedValuesOf?: (k: string) => string[];
  };
  try {
    return intl.supportedValuesOf?.("timeZone") ?? [];
  } catch {
    return [];
  }
};

type Draft = Omit<Schedule, "id" | "created" | "last" | "when" | "next">;

function blank(kind: ScheduleKind, scripts: Script[]): Draft {
  return {
    name: "",
    kind,
    days: [0, 1, 2, 3, 4, 5, 6],
    time: "02:00",
    tz: browserTz(),
    enabled: true,
    serials: [],
    flows: [],
    tags: "",
    env: {},
    update_apps: true,
    video: true,
    logcat: true,
    script:
      scripts.find((s) => s.name === "run_all.py")?.name ??
      scripts[0]?.name ??
      "",
  };
}

const bodyOf = (s: Schedule | Draft): Draft => ({
  name: s.name,
  kind: s.kind,
  days: s.days,
  time: s.time,
  tz: s.tz,
  enabled: s.enabled,
  serials: s.serials,
  flows: s.flows,
  tags: s.tags,
  env: s.env,
  update_apps: s.update_apps,
  video: s.video,
  logcat: s.logcat,
  script: s.script,
});

function Editor({
  start,
  id,
  flows,
  scripts,
  onClose,
  onSaved,
}: {
  start: Draft;
  id: string | null;
  flows: TestFlow[];
  scripts: Script[];
  onClose: () => void;
  onSaved: () => void;
}) {
  const { busy, run } = useAction();
  const phones = (
    usePoll<PhonesData>("/api/phones", 10000).data?.phones ?? []
  ).filter((p) => p.state !== "missing");
  const [d, setD] = useState<Draft>(start);
  const [envText, setEnvText] = useState(
    Object.entries(start.env)
      .map(([k, v]) => `${k}=${v}`)
      .join("\n"),
  );
  const zones = allZones();
  const set = (patch: Partial<Draft>) => setD((x) => ({ ...x, ...patch }));
  const flip = (list: string[], key: string) =>
    list.includes(key) ? list.filter((x) => x !== key) : [...list, key];
  const script = scripts.find((s) => s.name === d.script);
  const everyPhone = d.kind === "job" && script && !script.picks_phones;

  const save = async () => {
    let env: Record<string, string> = {};
    try {
      env = d.kind === "tests" ? parseEnv(envText) : {};
    } catch (e) {
      await run("save", () => Promise.reject(e));
      return;
    }
    const body = {
      ...d,
      env,
      serials: everyPhone ? [] : d.serials,
      days: [...d.days].sort((a, b) => a - b),
    };
    const r = await run("save", () =>
      id
        ? api(`/api/schedules/${id}`, { method: "PUT", body })
        : api("/api/schedules", { body }),
    );
    if (r) onSaved();
  };

  return (
    <Modal
      title={id ? `Edit ${start.name}` : "Add a schedule"}
      onClose={onClose}
      wide
    >
      <div className="grid gap-4">
        <label className="grid gap-1">
          <span className="font-medium">Name</span>
          <input
            className="field"
            value={d.name}
            maxLength={60}
            onChange={(e) => set({ name: e.target.value })}
            placeholder={
              d.kind === "tests"
                ? "Nightly smoke tests"
                : "Morning health check"
            }
          />
          <span className="text-[0.875rem] text-muted">
            Shown in alerts and on each run it starts.
          </span>
        </label>

        <div className="grid gap-1.5">
          <span className="flex flex-wrap items-center justify-between gap-2">
            <span className="font-medium">Days</span>
            <span className="flex gap-2">
              <button
                className="btn small"
                onClick={() => set({ days: [0, 1, 2, 3, 4, 5, 6] })}
              >
                Every day
              </button>
              <button
                className="btn small"
                onClick={() => set({ days: [0, 1, 2, 3, 4] })}
              >
                Weekdays
              </button>
              <button
                className="btn small"
                onClick={() => set({ days: [5, 6] })}
              >
                Weekends
              </button>
            </span>
          </span>
          <span className="flex flex-wrap gap-1.5">
            {DAYS.map((name, i) => {
              const on = d.days.includes(i);
              return (
                <button
                  key={name}
                  aria-pressed={on}
                  className={`w-12 rounded-md border-2 py-1 font-medium ${on ? "border-cobalt bg-cobalt text-white" : "border-line bg-white text-muted"}`}
                  onClick={() =>
                    set({
                      days: on ? d.days.filter((x) => x !== i) : [...d.days, i],
                    })
                  }
                >
                  {name}
                </button>
              );
            })}
          </span>
        </div>

        <div className="grid gap-3 sm:grid-cols-[10rem_1fr]">
          <label className="grid content-start gap-1">
            <span className="font-medium">Time</span>
            <input
              className="field"
              type="time"
              value={d.time}
              onChange={(e) => set({ time: e.target.value })}
            />
          </label>
          <label className="grid content-start gap-1">
            <span className="font-medium">Time zone</span>
            <input
              className="field"
              list="pf-zones"
              value={d.tz}
              onChange={(e) => set({ tz: e.target.value })}
            />
            <datalist id="pf-zones">
              {zones.map((z) => (
                <option key={z} value={z} />
              ))}
            </datalist>
            <span className="text-[0.875rem] text-muted">
              If the dashboard is off at that time, that day's run is skipped.
            </span>
          </label>
        </div>

        {d.kind === "job" && (
          <label className="grid gap-1">
            <span className="font-medium">Script</span>
            <select
              className="field"
              value={d.script}
              onChange={(e) => set({ script: e.target.value })}
            >
              {scripts.map((s) => (
                <option key={s.name} value={s.name}>
                  {s.name}
                </option>
              ))}
            </select>
          </label>
        )}

        {d.kind === "tests" && (
          <div className="grid gap-1">
            <span className="font-medium">Flows</span>
            <span className="text-[0.875rem] text-muted">
              None picked: every flow in the folder when it runs, so new flows
              are included.
            </span>
            <ul className="mt-1 grid gap-1.5">
              {flows.map((f) => (
                <li key={f.file}>
                  <Check
                    checked={d.flows.includes(f.file)}
                    onChange={() => set({ flows: flip(d.flows, f.file) })}
                  >
                    {f.name} <span className="text-muted">{f.file}</span>
                  </Check>
                </li>
              ))}
            </ul>
            <label className="mt-2 grid gap-1">
              <span className="font-medium">Only flows tagged</span>
              <input
                className="field"
                value={d.tags}
                onChange={(e) => set({ tags: e.target.value })}
                placeholder="Optional, for example smoke"
              />
            </label>
          </div>
        )}

        <div className="grid gap-1">
          <span className="font-medium">Phones</span>
          {everyPhone ? (
            <span className="text-muted">
              {d.script} runs on every phone (it doesn't read PF_SERIALS).
            </span>
          ) : (
            <>
              <span className="text-[0.875rem] text-muted">
                None picked: every phone that's ready and free when it runs.
                Busy phones are left out, not waited for.
              </span>
              <span className="mt-1 flex flex-wrap gap-2">
                {phones.map((p) => (
                  <label
                    key={p.serial}
                    className={`flex cursor-pointer items-center gap-2 rounded-md border-2 px-2 py-1 ${d.serials.includes(p.serial) ? "border-cobalt bg-white" : "border-line"}`}
                  >
                    <input
                      type="checkbox"
                      className="accent-[var(--color-cobalt)]"
                      checked={d.serials.includes(p.serial)}
                      onChange={() =>
                        set({ serials: flip(d.serials, p.serial) })
                      }
                    />
                    <Tape phone={p} size="sm" />
                  </label>
                ))}
              </span>
            </>
          )}
        </div>

        {d.kind === "tests" && (
          <>
            <fieldset className="grid gap-1.5">
              <legend className="mb-1 font-medium">Options</legend>
              <Check
                checked={d.update_apps}
                onChange={(v) => set({ update_apps: v })}
              >
                Install the newest build of the app first
              </Check>
              <Check checked={d.video} onChange={(v) => set({ video: v })}>
                Record the screen{" "}
                <span className="text-muted">
                  (kept only when a flow fails)
                </span>
              </Check>
              <Check checked={d.logcat} onChange={(v) => set({ logcat: v })}>
                Save each phone's log (logcat)
              </Check>
            </fieldset>
            <label className="grid gap-1">
              <span className="font-medium">Variables for the flows</span>
              <textarea
                className="field min-h-20 font-mono text-[0.9rem]"
                value={envText}
                onChange={(e) => setEnvText(e.target.value)}
                placeholder={
                  "One per line, NAME=value\nTEST_EMAIL=qa@example.com"
                }
                spellCheck={false}
              />
              <span className="text-[0.875rem] text-muted">
                Saved with the schedule in a file only the dashboard can read.
                Use a test account, not a real one.
              </span>
            </label>
          </>
        )}

        <Check checked={d.enabled} onChange={(v) => set({ enabled: v })}>
          On{" "}
          <span className="text-muted">
            (turn off to pause it without losing the settings)
          </span>
        </Check>

        <span className="flex flex-wrap gap-2">
          <button
            className="btn primary"
            disabled={!!busy || !d.name.trim() || !d.days.length}
            onClick={save}
          >
            {busy ? "Saving…" : id ? "Save" : "Add schedule"}
          </button>
          <button className="btn" onClick={onClose}>
            Cancel
          </button>
        </span>
      </div>
    </Modal>
  );
}

function LastRun({
  s,
  onOpenJob,
}: {
  s: Schedule;
  onOpenJob?: (id: string) => void;
}) {
  const last = s.last;
  if (!last) return <span className="text-muted">Hasn't run yet.</span>;
  const look = LAST[last.status] ?? LAST.error;
  const link = last.run_id ? (
    <a
      href={`/tests/${last.run_id}`}
      className="underline"
      onClick={(e) => {
        if (e.metaKey || e.ctrlKey) return;
        e.preventDefault();
        navigate(`/tests/${last.run_id}`);
      }}
    >
      See the run
    </a>
  ) : last.job_id && onOpenJob ? (
    <button className="underline" onClick={() => onOpenJob(last.job_id!)}>
      See the log
    </button>
  ) : null;
  return (
    <span className="grid gap-0.5">
      <span className="inline-flex flex-wrap items-center gap-x-2">
        <Dot color={look.color} className="size-2" />
        <span className="font-medium">{look.text}</span>
        <span className="text-muted">{at(last.at)}</span>
        {link}
      </span>
      {last.message && (
        <span className="text-[0.95rem] text-muted">{last.message}</span>
      )}
    </span>
  );
}

export default function Schedules({
  kind,
  flows = [],
  scripts = [],
  onOpenJob,
  onStarted,
}: {
  kind: ScheduleKind;
  flows?: TestFlow[];
  scripts?: Script[];
  /** Jobs page: open a job's log. */
  onOpenJob?: (id: string) => void;
  /** Something started from Run now; refresh the page's own list. */
  onStarted?: () => void;
}) {
  const { data, reload } = usePoll<{ schedules: Schedule[] }>(
    "/api/schedules",
    10000,
  );
  const { busy, run } = useAction();
  const [editing, setEditing] = useState<{
    id: string | null;
    d: Draft;
  } | null>(null);
  const mine = (data?.schedules ?? []).filter((s) => s.kind === kind);
  const canAdd = kind === "tests" ? flows.length > 0 : scripts.length > 0;

  return (
    <Section
      title="Schedules"
      aside={
        <button
          className="btn small"
          disabled={!canAdd}
          title={
            canAdd
              ? undefined
              : kind === "tests"
                ? "Upload a flow first"
                : "Add a script first"
          }
          onClick={() => setEditing({ id: null, d: blank(kind, scripts) })}
        >
          Add schedule
        </button>
      }
    >
      {mine.length ? (
        <ul>
          {mine.map((s) => (
            <li
              key={s.id}
              className="grid gap-2 border-b border-line/60 py-3 first:pt-0 last:border-0 last:pb-0"
            >
              <span className="flex flex-wrap items-start justify-between gap-2">
                <span className="grid gap-0.5">
                  <span className="font-medium">
                    {s.name}
                    {kind === "job" && (
                      <span className="font-normal text-muted">
                        {" "}
                        ({s.script})
                      </span>
                    )}
                  </span>
                  <span className="text-[0.95rem]">
                    {s.enabled ? (
                      s.when
                    ) : (
                      <span className="text-muted">Off. {s.when}</span>
                    )}
                  </span>
                  {s.enabled && s.next && (
                    <span className="text-[0.95rem] text-muted">
                      Next: {at(s.next)}
                    </span>
                  )}
                </span>
                <span className="flex flex-wrap gap-2">
                  <button
                    className="btn small"
                    disabled={!!busy}
                    onClick={async () => {
                      const r = await run(`run-${s.id}`, () =>
                        api<{ message: string; run_id?: string }>(
                          `/api/schedules/${s.id}/run`,
                          { body: {} },
                        ),
                      );
                      reload();
                      onStarted?.();
                      if (r?.run_id) navigate(`/tests/${r.run_id}`);
                    }}
                  >
                    {busy === `run-${s.id}` ? "Starting…" : "Run now"}
                  </button>
                  <button
                    className="btn small"
                    onClick={() => setEditing({ id: s.id, d: bodyOf(s) })}
                  >
                    Edit
                  </button>
                  <button
                    className="btn small"
                    disabled={!!busy}
                    onClick={async () => {
                      await run(
                        `pause-${s.id}`,
                        () =>
                          api(`/api/schedules/${s.id}`, {
                            method: "PUT",
                            body: { ...bodyOf(s), enabled: !s.enabled },
                          }),
                        () =>
                          s.enabled
                            ? `Turned off ${s.name}.`
                            : `Turned on ${s.name}.`,
                      );
                      reload();
                    }}
                  >
                    {s.enabled ? "Turn off" : "Turn on"}
                  </button>
                  <ConfirmButton
                    className="small"
                    label="Delete"
                    confirm="Delete schedule"
                    disabled={!!busy}
                    onConfirm={async () => {
                      await run(`del-${s.id}`, () =>
                        api(`/api/schedules/${s.id}`, { method: "DELETE" }),
                      );
                      reload();
                    }}
                  />
                </span>
              </span>
              <LastRun s={s} onOpenJob={onOpenJob} />
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-muted">
          {kind === "tests"
            ? "Run the tests on their own, for example every night at 2 AM. The result goes to your alert webhook if one is set in Settings."
            : "Run a script on its own at set times. How it ended goes to your alert webhook if one is set in Settings."}
        </p>
      )}
      {editing && (
        <Editor
          start={editing.d}
          id={editing.id}
          flows={flows}
          scripts={scripts}
          onClose={() => setEditing(null)}
          onSaved={() => {
            setEditing(null);
            reload();
          }}
        />
      )}
    </Section>
  );
}
