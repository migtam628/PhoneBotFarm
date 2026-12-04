import { useRef, useState, type ReactNode } from "react";
import { ago, api, bytes, usePoll, type AppPhone, type AppSource, type AppsData, type LabApp } from "../api";
import { ConfirmButton, Dot, ErrorLine, Modal, PageHead, Section, Tape, useAction } from "../components/ui";

function Field({ label, help, children }: { label: string; help?: ReactNode; children: ReactNode }) {
  return (
    <label className="grid gap-1">
      <span className="font-medium">{label}</span>
      {children}
      {help && <span className="text-[0.875rem] text-muted">{help}</span>}
    </label>
  );
}

function sourceText(a: LabApp) {
  if (a.source === "github") return `GitHub releases of ${a.repo}, file ${a.asset}${a.prereleases ? ", pre-releases included" : ""}`;
  if (a.source === "url") return `Download link ${a.url}`;
  return "APKs you upload";
}

const PHONE_STATE: Record<string, string> = {
  unauthorized: "Needs Allow on the phone",
  offline: "Offline",
  "no-permissions": "No USB permission",
  missing: "Not connected",
};

function status(p: AppPhone): { text: string; color: string } {
  if (p.state === "installing") return { text: "Installing…", color: "var(--color-cobalt)" };
  if (p.state === "failed") return { text: "Install failed", color: "var(--color-hot)" };
  if (p.phone_state !== "device") return { text: PHONE_STATE[p.phone_state] ?? p.phone_state, color: "var(--color-gone)" };
  if (p.state === "current") return { text: "Up to date", color: "var(--color-ok)" };
  if (p.state === "waiting") return { text: "Waiting for its job to end", color: "var(--color-warn)" };
  if (p.state === "newer") return { text: "Has a newer version", color: "var(--color-warn)" };
  return { text: "Not checked yet", color: "var(--color-gone)" };
}

function PhoneRows({ app, onChanged }: { app: LabApp; onChanged: () => void }) {
  const { busy, run } = useAction();
  if (!app.phones.length) return <p className="text-muted">No phones yet.</p>;
  return (
    // A table on wider screens; on a phone each row stacks: label, then version, status and action.
    <table className="block w-full text-left text-[0.95rem] sm:table sm:table-fixed">
      <colgroup>
        <col className="sm:w-28" />
        <col className="sm:w-44" />
        <col />
        <col className="sm:w-52" />
      </colgroup>
      <thead className="hidden text-muted sm:table-header-group">
        <tr className="border-b border-line">
          <th className="px-1 py-1.5 font-medium">Phone</th>
          <th className="px-1 py-1.5 font-medium">On the phone</th>
          <th className="px-1 py-1.5 font-medium">Status</th>
          <th className="px-1 py-1.5" />
        </tr>
      </thead>
      <tbody className="block sm:table-row-group">
        {app.phones.map((p) => {
          const s = status(p);
          const fixable = app.current && p.phone_state === "device" && (p.state === "failed" || p.state === "newer");
          return (
            <tr key={p.serial} className="grid grid-cols-[4.5rem_1fr] gap-x-3 gap-y-1 border-b border-line/60 py-2.5 align-top last:border-0 sm:table-row sm:py-0">
              <td className="row-span-3 sm:px-1 sm:py-2">
                <Tape phone={p} size="sm" />
              </td>
              <td className="reading sm:px-1 sm:py-2">{p.version || <span className="font-normal text-muted">Unknown</span>}</td>
              <td className="sm:px-1 sm:py-2">
                <span className="inline-flex items-center gap-2">
                  <Dot color={s.color} />
                  {s.text}
                </span>
                {p.message && <p className={`mt-0.5 max-w-md text-[0.875rem] ${p.state === "failed" ? "text-hot" : "text-muted"}`}>{p.message}</p>}
              </td>
              <td className="empty:hidden sm:px-1 sm:py-2 sm:text-right">
                {fixable && (
                  <ConfirmButton
                    className="small"
                    label="Uninstall and install"
                    confirm="Uninstall, clearing its data"
                    disabled={!!busy}
                    onConfirm={async () => {
                      await run(p.serial, () => api<{ message: string }>(`/api/apps/${app.id}/phones/${encodeURIComponent(p.serial)}/reinstall`, { method: "POST" }));
                      onChanged();
                    }}
                  />
                )}
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

function AppCard({ app, onEdit, onChanged }: { app: LabApp; onEdit: () => void; onChanged: () => void }) {
  const { busy, run } = useAction();
  const file = useRef<HTMLInputElement>(null);
  const ready = app.phones.filter((p) => p.phone_state === "device");
  const upToDate = ready.filter((p) => p.state === "current").length;
  const working = !!app.activity || app.phones.some((p) => p.state === "installing");

  const upload = async (f: File) => {
    const form = new FormData();
    form.append("file", f);
    await run("upload", () => api<{ message: string }>(`/api/apps/${app.id}/upload`, { form }));
    if (file.current) file.current.value = "";
    onChanged();
  };

  return (
    <Section
      title={app.name}
      aside={
        <div className="flex flex-wrap gap-2">
          {app.source !== "upload" && (
            <button className="btn small" disabled={!!busy || working} onClick={async () => (await run("check", () => api(`/api/apps/${app.id}/check`, { method: "POST" })), onChanged())}>
              Check now
            </button>
          )}
          <button className="btn small" disabled={!!busy} onClick={() => file.current?.click()}>
            Upload APK
          </button>
          <input ref={file} type="file" accept=".apk" className="hidden" onChange={(e) => e.target.files?.[0] && upload(e.target.files[0])} />
          <button
            className="btn small primary"
            disabled={!!busy || working || !app.current}
            onClick={async () => (await run("install", () => api(`/api/apps/${app.id}/install`, { body: {} })), onChanged())}
          >
            Install now
          </button>
          <button className="btn small" onClick={onEdit}>
            Edit
          </button>
        </div>
      }
    >
      <p className="-mt-2 mb-4 text-[0.95rem] break-words text-muted">{sourceText(app)}</p>

      <div className="mb-4 grid gap-1">
        {app.current ? (
          <>
            <p className="flex flex-wrap items-baseline gap-x-3">
              <span className="reading text-[1.75rem] leading-none">{app.current.label}</span>
              <span className="text-muted">{app.current.package}</span>
            </p>
            <p className="text-[0.9rem] text-muted">
              {app.current.origin}, {bytes(app.current.size)}, fetched {ago(app.current.fetched)}. {app.auto ? "New builds install by themselves." : "Automatic installs are off; use Install now."}
            </p>
          </>
        ) : (
          <p className="text-muted">{app.source === "upload" ? "No build yet. Upload an APK to start." : "No build yet."}</p>
        )}
        {app.activity ? (
          <p className="font-medium text-cobalt">{app.activity}</p>
        ) : (
          app.check.at &&
          (app.check.ok ? (
            <p className="text-[0.9rem] text-muted">
              Checked {ago(app.check.at)}: {app.check.message}
            </p>
          ) : (
            <p className="rounded-md border border-hot/30 bg-hot/10 px-3 py-2 text-hot">
              {app.check.message} <span className="text-[0.875rem] opacity-80">({ago(app.check.at)})</span>
            </p>
          ))
        )}
      </div>

      {app.current && ready.length > 0 && (
        <p className="mb-2 font-medium">
          Up to date on {upToDate} of {ready.length} ready {ready.length === 1 ? "phone" : "phones"}.
        </p>
      )}
      <PhoneRows app={app} onChanged={onChanged} />
    </Section>
  );
}

const BLANK: AppSource = { name: "", source: "github", repo: "", asset: "*.apk", prereleases: false, url: "", auto: true };

function AppForm({ app, onClose, onSaved }: { app: LabApp | null; onClose: () => void; onSaved: () => void }) {
  const [f, setF] = useState<AppSource>(app ? { name: app.name, source: app.source, repo: app.repo, asset: app.asset || "*.apk", prereleases: app.prereleases, url: app.url, auto: app.auto } : BLANK);
  const set = (patch: Partial<AppSource>) => setF((x) => ({ ...x, ...patch }));
  const { busy, run } = useAction();
  const sources: { value: AppSource["source"]; label: string }[] = [
    { value: "github", label: "GitHub releases" },
    { value: "url", label: "Download link" },
    { value: "upload", label: "Upload only" },
  ];
  return (
    <Modal title={app ? `Edit ${app.name}` : "Add an app"} onClose={onClose}>
      <form
        className="grid gap-4"
        onSubmit={async (e) => {
          e.preventDefault();
          const r = await run("save", () => api<{ message: string }>(app ? `/api/apps/${app.id}` : "/api/apps", { method: app ? "PUT" : "POST", body: f }));
          if (r) onSaved();
        }}
      >
        <Field label="Name">
          <input className="field" value={f.name} onChange={(e) => set({ name: e.target.value })} placeholder="MT Tech technician" maxLength={60} required />
        </Field>
        <fieldset className="grid gap-2">
          <legend className="mb-1 font-medium">Builds come from</legend>
          <div className="flex flex-wrap gap-2">
            {sources.map((s) => (
              <label key={s.value} className={`btn small cursor-pointer ${f.source === s.value ? "primary" : ""}`}>
                <input type="radio" name="source" value={s.value} checked={f.source === s.value} onChange={() => set({ source: s.value })} className="sr-only" />
                {s.label}
              </label>
            ))}
          </div>
        </fieldset>
        {f.source === "github" && (
          <>
            <Field label="Repository" help="owner/name, or paste the repo's GitHub address.">
              <input className="field" value={f.repo} onChange={(e) => set({ repo: e.target.value })} placeholder="migtam628/mt-tech-app" required />
            </Field>
            <Field
              label="APK file in the release"
              help={
                <>
                  Use * as a wildcard. It has to match exactly one file, for example <code className="whitespace-nowrap">*-release.apk</code>.
                </>
              }
            >
              <input className="field" value={f.asset} onChange={(e) => set({ asset: e.target.value })} required />
            </Field>
            <label className="flex items-center gap-2">
              <input type="checkbox" checked={f.prereleases} onChange={(e) => set({ prereleases: e.target.checked })} />
              Include pre-releases
            </label>
          </>
        )}
        {f.source === "url" && (
          <Field label="Download link" help="A link that always serves the newest APK, such as your build server's latest artifact.">
            <input className="field" type="url" value={f.url} onChange={(e) => set({ url: e.target.value })} placeholder="https://builds.example.com/tech/latest.apk" required />
          </Field>
        )}
        {f.source === "upload" && <p className="text-muted">You add each build with Upload APK on the app's card.</p>}
        <label className="flex items-start gap-2">
          <input type="checkbox" className="mt-1" checked={f.auto} onChange={(e) => set({ auto: e.target.checked })} />
          <span>
            Install new builds by themselves
            <span className="block text-[0.875rem] text-muted">On every ready phone that isn't running a job. Busy phones get it when their job ends.</span>
          </span>
        </label>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <button className="btn primary" disabled={!!busy || !f.name.trim()}>
            {app ? "Save app" : "Add app"}
          </button>
          {app && (
            <ConfirmButton
              label="Delete app"
              confirm="Delete; it stays on the phones"
              onConfirm={async () => {
                if (await run("delete", () => api<{ message: string }>(`/api/apps/${app.id}`, { method: "DELETE" }))) onSaved();
              }}
            />
          )}
        </div>
      </form>
    </Modal>
  );
}

function Options({ data, onSaved }: { data: AppsData; onSaved: () => void }) {
  const [token, setToken] = useState("");
  const [minutes, setMinutes] = useState(String(data.poll_minutes));
  const { busy, run } = useAction();
  const save = async (body: { token?: string; poll_minutes?: number }, ok: string) => {
    if (
      await run(
        "opts",
        () => api("/api/apps/settings", { method: "PUT", body }),
        () => ok,
      )
    ) {
      setToken("");
      onSaved();
    }
  };
  return (
    <Section title="GitHub access and checks">
      <form
        className="grid gap-4"
        onSubmit={(e) => {
          e.preventDefault();
          save({ poll_minutes: Number(minutes), ...(token ? { token } : {}) }, "Saved.");
        }}
      >
        <div className="grid items-start gap-4 sm:grid-cols-[1fr_12rem]">
          <Field
            label="GitHub token"
            help={
              data.has_token
                ? "Saved. Paste a new one to replace it."
                : "Needed for private repos, and lifts GitHub's limit of 60 checks an hour. Make a fine-grained token with read-only Contents access to your app repos."
            }
          >
            <input className="field" type="password" autoComplete="off" value={token} onChange={(e) => setToken(e.target.value)} placeholder={data.has_token ? "••••••••" : "github_pat_…"} />
          </Field>
          <Field label="Check every (minutes)">
            <input className="field" inputMode="numeric" value={minutes} onChange={(e) => setMinutes(e.target.value)} />
          </Field>
        </div>
        <div className="flex flex-wrap gap-2">
          <button className="btn primary" disabled={!!busy}>
            Save
          </button>
          {data.has_token && (
            <button type="button" className="btn" disabled={!!busy} onClick={() => save({ token: "" }, "Token removed.")}>
              Remove token
            </button>
          )}
        </div>
        <p className="text-[0.875rem] text-muted">The token is kept on the lab computer only and is never shown again.</p>
      </form>
    </Section>
  );
}

export default function AppsPage() {
  const [fast, setFast] = useState(false);
  const { data, error, reload } = usePoll<AppsData>("/api/apps", fast ? 2000 : 8000);
  const [editing, setEditing] = useState<LabApp | "new" | null>(null);
  const working = !!data?.apps.some((a) => a.activity || a.phones.some((p) => p.state === "installing"));
  if (working !== fast) setFast(working);
  const changed = () => {
    setFast(true);
    reload();
  };

  return (
    <div>
      <PageHead title="Apps">
        <button className="btn primary" onClick={() => setEditing("new")}>
          Add an app
        </button>
      </PageHead>
      <ErrorLine text={error} />
      {data && (
        <div className="grid grid-cols-[minmax(0,1fr)] gap-5">
          {data.apps.length === 0 && (
            <Section title="Keep your apps on every phone">
              <p className="max-w-2xl text-muted">
                Add your technician and client apps here. The dashboard watches each app's GitHub releases or download link, and installs every new build on the phones that are ready and not running a
                job.
              </p>
              <button className="btn primary mt-4" onClick={() => setEditing("new")}>
                Add an app
              </button>
            </Section>
          )}
          {data.apps.map((a) => (
            <AppCard key={a.id} app={a} onEdit={() => setEditing(a)} onChanged={changed} />
          ))}
          <div className="max-w-3xl">
            <Options key={`${data.has_token}-${data.poll_minutes}`} data={data} onSaved={reload} />
          </div>
        </div>
      )}
      {editing && (
        <AppForm
          app={editing === "new" ? null : editing}
          onClose={() => setEditing(null)}
          onSaved={() => {
            setEditing(null);
            changed();
          }}
        />
      )}
    </div>
  );
}
