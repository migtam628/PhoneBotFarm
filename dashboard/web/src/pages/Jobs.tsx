import { useEffect, useRef, useState } from "react";
import {
  api,
  ago,
  duration,
  usePoll,
  type Job,
  type PhonesData,
  type Script,
} from "../api";
import {
  Dot,
  ErrorLine,
  Modal,
  PageHead,
  Section,
  Tape,
  useAction,
} from "../components/ui";
import Schedules from "../components/Schedules";

const STATUS: Record<Job["status"], { text: string; color: string }> = {
  running: { text: "Running", color: "var(--color-cobalt)" },
  ok: { text: "Finished", color: "var(--color-ok)" },
  failed: { text: "Failed", color: "var(--color-hot)" },
  stopped: { text: "Stopped", color: "var(--color-gone)" },
  interrupted: { text: "Cut off by a restart", color: "var(--color-warn)" },
};

const SHOW = 400_000; // characters of output kept on screen; the full log is a download

interface LogPage {
  text: string;
  offset: number;
  size: number;
  skipped: number;
  more: boolean;
  job: Job;
}

function LogView({ job, onClose }: { job: Job; onClose: () => void }) {
  const [text, setText] = useState("");
  const [info, setInfo] = useState<Job>(job);
  const [trimmed, setTrimmed] = useState(false);
  const offset = useRef(0);
  const box = useRef<HTMLPreElement>(null);
  const { run } = useAction();

  useEffect(() => {
    let stop = false;
    let t: number | undefined;
    const tick = async () => {
      try {
        // The first read starts near the end of a long log; later reads continue from there.
        const q =
          offset.current === 0
            ? `offset=0&tail=${SHOW}`
            : `offset=${offset.current}`;
        const r = await api<LogPage>(`/api/jobs/${job.id}/log?${q}`);
        if (stop) return;
        offset.current = r.offset;
        if (r.skipped) setTrimmed(true);
        if (r.text)
          setText((x) => {
            const all = x + r.text;
            if (all.length > SHOW) setTrimmed(true);
            return all.slice(-SHOW);
          });
        setInfo(r.job);
        // Keep reading while output is left, even after the job has ended.
        if (r.more) t = window.setTimeout(tick, 0);
        else if (r.job.status === "running") t = window.setTimeout(tick, 1000);
      } catch {
        if (!stop) t = window.setTimeout(tick, 3000);
      }
    };
    tick();
    return () => {
      stop = true;
      window.clearTimeout(t);
    };
  }, [job.id]);

  useEffect(() => {
    const el = box.current;
    if (el && el.scrollHeight - el.scrollTop - el.clientHeight < 80)
      el.scrollTop = el.scrollHeight;
  }, [text]);

  const s = STATUS[info.status];
  return (
    <Modal title={`${info.script} log`} onClose={onClose} wide>
      <div className="mb-3 flex flex-wrap items-center gap-3">
        <span className="flex items-center gap-2 font-medium">
          <Dot color={s.color} /> {s.text}
          {info.exit_code != null && info.status !== "ok"
            ? ` (exit ${info.exit_code})`
            : ""}
        </span>
        <span className="text-muted">
          {info.all_phones
            ? "Every phone"
            : `${info.serials.length} phone${info.serials.length > 1 ? "s" : ""}`}
          , started {ago(info.started)}
        </span>
        {info.status === "running" && (
          <button
            className="btn small danger ml-auto"
            onClick={() =>
              run(
                "stop",
                () => api(`/api/jobs/${info.id}/stop`, { method: "POST" }),
                () => "Stopping the job.",
              )
            }
          >
            Stop job
          </button>
        )}
      </div>
      {trimmed && (
        <p className="mb-2 text-[0.9rem] text-muted">
          Showing the end of a long log.{" "}
          <a
            className="font-medium text-cobalt underline"
            href={`/api/jobs/${info.id}/log.txt`}
            download
          >
            Download the full log
          </a>
        </p>
      )}
      <pre
        ref={box}
        className="h-[50vh] overflow-auto rounded-md bg-ink p-3 text-[0.85rem] leading-relaxed whitespace-pre-wrap text-[#dfe6ee]"
      >
        {text ||
          (info.status === "running"
            ? "Waiting for output"
            : "This job printed nothing.")}
      </pre>
    </Modal>
  );
}

export default function JobsPage() {
  const { data, error, reload } = usePoll<{
    scripts: Script[];
    jobs: Job[];
    pf_dir: string;
  }>("/api/jobs", 3000);
  const { data: ph } = usePoll<PhonesData>("/api/phones", 5000);
  const preset =
    new URLSearchParams(location.search)
      .get("phones")
      ?.split(",")
      .filter(Boolean) ?? [];
  const [script, setScript] = useState("");
  const [chosen, setChosen] = useState<Set<string>>(new Set(preset));
  const [viewing, setViewing] = useState<Job | null>(null);
  const [showScript, setShowScript] = useState<{
    name: string;
    text: string;
  } | null>(null);
  const [replace, setReplace] = useState(false);
  const file = useRef<HTMLInputElement>(null);
  const { busy, run } = useAction();

  const scripts = data?.scripts ?? [];
  const jobs = data?.jobs ?? [];
  const phones = (ph?.phones ?? []).filter((p) => p.state === "device");
  useEffect(() => {
    if (!script && scripts.length)
      setScript(
        scripts.find((s) => s.name === "run_all.py")?.name ?? scripts[0].name,
      );
  }, [scripts, script]);

  const current = scripts.find((x) => x.name === script);
  const everyPhone = current ? !current.picks_phones : false;
  const name = (serial: string) =>
    ph?.phones.find((p) => p.serial === serial) ?? { label: "", serial };
  const toggle = (s: string) =>
    setChosen((c) => {
      const n = new Set(c);
      if (n.has(s)) n.delete(s);
      else n.add(s);
      return n;
    });

  async function start() {
    const serials = everyPhone ? [] : [...chosen];
    const job = await run(
      "start",
      () => api<Job>("/api/jobs", { body: { script, serials } }),
      (j) => `Started ${j.script}.`,
    );
    if (job) {
      setViewing(job);
      reload();
    }
  }

  return (
    <div>
      <PageHead title="Jobs" />
      <ErrorLine text={error} />
      <div className="grid grid-cols-[minmax(0,1fr)] gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.25fr)]">
        <div className="grid content-start gap-5">
          <Section title="Run a script">
            {scripts.length ? (
              <>
                <label className="mb-1 block font-medium" htmlFor="script">
                  Script
                </label>
                <div className="mb-4 flex gap-2">
                  <select
                    id="script"
                    className="field"
                    value={script}
                    onChange={(e) => setScript(e.target.value)}
                  >
                    {scripts.map((s) => (
                      <option key={s.name}>{s.name}</option>
                    ))}
                  </select>
                  <button
                    className="btn"
                    disabled={!script}
                    onClick={() =>
                      run(
                        "view",
                        () =>
                          api<{ name: string; text: string }>(
                            `/api/scripts/${script}`,
                          ),
                        () => undefined,
                      ).then((r) => r && setShowScript(r))
                    }
                  >
                    View
                  </button>
                </div>
                {everyPhone ? (
                  <p className="mb-4 rounded-md border border-warn/40 bg-white px-3 py-2 text-[0.95rem]">
                    <strong className="font-semibold">
                      {script} runs on every phone.
                    </strong>{" "}
                    It doesn't read <code>PF_SERIALS</code>, so it can't be
                    limited to some phones, and it waits until no other job is
                    running on any of them. To pick phones, read{" "}
                    <code>PF_SERIALS</code> in the script (the example{" "}
                    <code>run_all.py</code> shows how).
                  </p>
                ) : (
                  <>
                    <div className="mb-1 flex items-center justify-between">
                      <span className="font-medium">Phones</span>
                      <span className="flex gap-2">
                        <button
                          className="btn small"
                          onClick={() =>
                            setChosen(
                              new Set(
                                phones
                                  .filter((p) => !p.busy)
                                  .map((p) => p.serial),
                              ),
                            )
                          }
                        >
                          All free
                        </button>
                        <button
                          className="btn small"
                          onClick={() => setChosen(new Set())}
                        >
                          None
                        </button>
                      </span>
                    </div>
                    <div className="mb-2 flex flex-wrap gap-2">
                      {phones.map((p) => (
                        <label
                          key={p.serial}
                          className={`flex cursor-pointer items-center gap-2 rounded-md border-2 px-2 py-1 ${chosen.has(p.serial) ? "border-cobalt bg-white" : "border-line"} ${p.busy ? "opacity-50" : ""}`}
                          title={p.busy ? "Already running a job" : undefined}
                        >
                          <input
                            type="checkbox"
                            className="accent-[var(--color-cobalt)]"
                            checked={chosen.has(p.serial)}
                            onChange={() => toggle(p.serial)}
                            disabled={p.busy}
                          />
                          <Tape phone={p} size="sm" />
                        </label>
                      ))}
                    </div>
                    <p className="mb-4 text-[0.9rem] text-muted">
                      {chosen.size
                        ? `${chosen.size} picked.`
                        : "None picked: the job runs on every ready phone."}{" "}
                      The script gets them in <code>PF_SERIALS</code>. Each
                      phone runs one job at a time.
                    </p>
                  </>
                )}
                <button
                  className="btn primary"
                  disabled={!script || !!busy}
                  onClick={start}
                >
                  Run {script || "script"}
                </button>
              </>
            ) : (
              <p className="text-muted">
                No scripts in {data?.pf_dir ?? "~/pf"} yet. Upload one below.
              </p>
            )}

            <div className="mt-6 border-t border-line pt-4">
              <h3 className="mb-2 font-semibold">Add a script</h3>
              <div className="flex flex-wrap items-center gap-2">
                <input
                  ref={file}
                  type="file"
                  accept=".py"
                  className="field max-w-xs"
                />
                <label className="flex items-center gap-1.5 text-[0.95rem]">
                  <input
                    type="checkbox"
                    checked={replace}
                    onChange={(e) => setReplace(e.target.checked)}
                  />{" "}
                  Replace if it exists
                </label>
                <button
                  className="btn"
                  disabled={!!busy}
                  onClick={async () => {
                    const f = file.current?.files?.[0];
                    if (!f) return;
                    const form = new FormData();
                    form.append("file", f);
                    form.append("overwrite", String(replace));
                    const r = await run(
                      "upload",
                      () => api<Script>("/api/scripts", { form }),
                      (s) => `Added ${s.name}.`,
                    );
                    if (r) {
                      if (file.current) file.current.value = "";
                      setScript(r.name);
                      reload();
                    }
                  }}
                >
                  Upload
                </button>
              </div>
            </div>
          </Section>
          <Schedules
            kind="job"
            scripts={scripts}
            onStarted={reload}
            onOpenJob={(id) => {
              const j = jobs.find((x) => x.id === id);
              if (j) setViewing(j);
            }}
          />
        </div>

        <Section title="History">
          {jobs.length ? (
            <div className="-mx-1 overflow-x-auto">
              <table className="w-full min-w-[30rem] text-left text-[0.95rem]">
                <thead className="text-muted">
                  <tr>
                    <th className="px-1 py-1.5 font-medium">Script</th>
                    <th className="px-1 py-1.5 font-medium">Result</th>
                    <th className="px-1 py-1.5 font-medium">Phones</th>
                    <th className="px-1 py-1.5 font-medium">Started</th>
                    <th className="px-1 py-1.5 font-medium">Took</th>
                  </tr>
                </thead>
                <tbody>
                  {jobs.map((j) => (
                    <tr
                      key={j.id}
                      className="cursor-pointer border-t border-line hover:bg-white"
                      onClick={() => setViewing(j)}
                    >
                      <td className="px-1 py-2 font-medium">
                        <button
                          className="text-left hover:underline"
                          onClick={() => setViewing(j)}
                        >
                          {j.script}
                        </button>
                      </td>
                      <td className="px-1 py-2">
                        <span className="flex items-center gap-1.5">
                          <Dot
                            color={STATUS[j.status].color}
                            className="size-2"
                          />
                          {STATUS[j.status].text}
                        </span>
                      </td>
                      <td className="px-1 py-2">
                        <span className="flex flex-wrap gap-1">
                          {j.serials.slice(0, 4).map((s) => (
                            <Tape key={s} phone={name(s)} size="sm" />
                          ))}
                          {j.serials.length > 4 && (
                            <span className="text-muted">
                              +{j.serials.length - 4}
                            </span>
                          )}
                        </span>
                      </td>
                      <td className="px-1 py-2 text-muted">{ago(j.started)}</td>
                      <td className="px-1 py-2 reading">
                        {j.ended ? duration(j.ended - j.started) : ""}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p className="text-muted">
              Jobs you run show up here with their output.
            </p>
          )}
        </Section>
      </div>
      {viewing && (
        <LogView
          job={viewing}
          onClose={() => {
            setViewing(null);
            reload();
          }}
        />
      )}
      {showScript && (
        <Modal title={showScript.name} onClose={() => setShowScript(null)} wide>
          <pre className="max-h-[60vh] overflow-auto rounded-md bg-ink p-3 text-[0.85rem] leading-relaxed text-[#dfe6ee]">
            {showScript.text}
          </pre>
        </Modal>
      )}
    </div>
  );
}
