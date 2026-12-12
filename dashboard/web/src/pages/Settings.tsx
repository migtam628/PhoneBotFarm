import { useEffect, useState, type ReactNode } from "react";
import { api, usePoll, type LabSettings } from "../api";
import { readBudgetSetting, writeBudgetSetting } from "../components/useLiveTiles";
import { parseBudgetSetting } from "../liveBudget";
import { ErrorLine, PageHead, Section, useAction, useToast } from "../components/ui";

function Field({ label, help, children }: { label: string; help?: string; children: ReactNode }) {
  return (
    <label className="grid gap-1">
      <span className="font-medium">{label}</span>
      {children}
      {help && <span className="text-[0.875rem] text-muted">{help}</span>}
    </label>
  );
}

function LabForm({ s, onSaved }: { s: LabSettings; onSaved: (s: LabSettings) => void }) {
  const [expected, setExpected] = useState(String(s.expected));
  const [warn, setWarn] = useState(String(s.temp_warn));
  const [unplug, setUnplug] = useState(String(s.temp_unplug));
  const [url, setUrl] = useState(s.alert_url);
  const { busy, run } = useAction();
  return (
    <Section title="Lab">
      <form
        className="grid gap-4"
        onSubmit={async (e) => {
          e.preventDefault();
          const r = await run("save", () => api<LabSettings>("/api/settings", { method: "PUT", body: { expected: Number(expected), temp_warn: Number(warn), temp_unplug: Number(unplug), alert_url: url } }), () => "Settings saved.");
          if (r) onSaved(r);
        }}
      >
        <div className="grid gap-4 sm:grid-cols-3">
          <Field label="Phones in the lab" help="Fewer than this sends an alert.">
            <input className="field" inputMode="numeric" value={expected} onChange={(e) => setExpected(e.target.value)} />
          </Field>
          <Field label="Warn at (°C)" help="Battery temperature.">
            <input className="field" inputMode="decimal" value={warn} onChange={(e) => setWarn(e.target.value)} />
          </Field>
          <Field label="Unplug at (°C)" help="Pull the phone off power.">
            <input className="field" inputMode="decimal" value={unplug} onChange={(e) => setUnplug(e.target.value)} />
          </Field>
        </div>
        <Field label="Alert webhook" help="Alerts are POSTed here as text=… (ntfy.sh, a Slack or Discord webhook, n8n). Leave blank for none.">
          <input className="field" type="url" value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://ntfy.sh/your-lab-topic" />
        </Field>
        <div className="flex flex-wrap gap-2">
          <button className="btn primary" disabled={!!busy}>
            Save settings
          </button>
          <button type="button" className="btn" disabled={!!busy || !s.alert_url} onClick={() => run("test", () => api<{ message: string }>("/api/settings/test-alert", { method: "POST" }))} title={s.alert_url ? undefined : "Save a webhook first"}>
            Send a test alert
          </button>
        </div>
        <p className="text-[0.875rem] text-muted">
          Saved to {s.conf_path || "the lab settings file"}, which the pf- commands read too. Lab user {s.user || "unknown"}, files in {s.pf_dir}.
        </p>
      </form>
    </Section>
  );
}

function LiveForm() {
  const [value, setValue] = useState(() => String(readBudgetSetting() ?? ""));
  const toast = useToast();
  return (
    <Section title="Live screens in this browser">
      <form
        className="grid gap-4"
        onSubmit={(e) => {
          e.preventDefault();
          const n = parseBudgetSetting(value);
          writeBudgetSetting(n);
          setValue(n == null ? "" : String(n));
          toast(n == null ? "Live screens: Auto. Reload the page to apply." : `Live screens: ${n} at once. Reload the page to apply.`);
        }}
      >
        <Field label="Live screens at once" help="Leave blank for Auto: the page starts with 24 and adds or drops screens to keep them smooth. A number fixes it. The rest show a picture that refreshes every 30 seconds or more, and go live when you point at them.">
          <input className="field max-w-40" inputMode="numeric" value={value} onChange={(e) => setValue(e.target.value)} placeholder="Auto" />
        </Field>
        <div>
          <button className="btn primary">Save</button>
        </div>
        <p className="text-[0.875rem] text-muted">Saved in this browser only, so another computer can use a different number.</p>
      </form>
    </Section>
  );
}

function PlugForm({ s, onSaved }: { s: LabSettings; onSaved: () => void }) {
  const [host, setHost] = useState(s.plug.host);
  const [user, setUser] = useState(s.plug.username);
  const [pw, setPw] = useState("");
  const { busy, run } = useAction();
  return (
    <Section title="Hub smart plug">
      <form
        className="grid gap-4"
        onSubmit={async (e) => {
          e.preventDefault();
          const r = await run("plug", () => api("/api/settings/plug", { method: "PUT", body: { host, username: user, password: pw || null } }), () => (host ? "Plug saved. Check it on the Host page." : "Plug removed."));
          if (r) {
            setPw("");
            onSaved();
          }
        }}
      >
        <Field label="Plug address" help="Give it a fixed address in your router, for example 192.168.50.20.">
          <input className="field" value={host} onChange={(e) => setHost(e.target.value)} placeholder="192.168.50.20" />
        </Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Kasa account email">
            <input className="field" autoComplete="off" value={user} onChange={(e) => setUser(e.target.value)} />
          </Field>
          <Field label="Kasa account password" help={s.plug.has_password ? "Saved. Leave blank to keep it." : undefined}>
            <input className="field" type="password" autoComplete="new-password" value={pw} onChange={(e) => setPw(e.target.value)} />
          </Field>
        </div>
        <div>
          <button className="btn primary" disabled={!!busy}>
            Save plug
          </button>
        </div>
      </form>
    </Section>
  );
}

function PasswordForm({ onChanged }: { onChanged: () => void }) {
  const [cur, setCur] = useState("");
  const [next, setNext] = useState("");
  const [again, setAgain] = useState("");
  const { busy, run } = useAction();
  const mismatch = again.length > 0 && next !== again;
  return (
    <Section title="Dashboard password">
      <form
        className="grid gap-4"
        onSubmit={async (e) => {
          e.preventDefault();
          const r = await run("pw", () => api<{ message: string }>("/api/settings/password", { body: { current: cur, new: next } }));
          if (r) onChanged();
        }}
      >
        <Field label="Current password">
          <input className="field" type="password" autoComplete="current-password" value={cur} onChange={(e) => setCur(e.target.value)} />
        </Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="New password" help="At least 8 characters.">
            <input className="field" type="password" autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} />
          </Field>
          <Field label="New password again">
            <input className="field" type="password" autoComplete="new-password" value={again} onChange={(e) => setAgain(e.target.value)} aria-invalid={mismatch} />
          </Field>
        </div>
        {mismatch && <p className="text-hot">The new passwords don't match.</p>}
        <div>
          <button className="btn primary" disabled={!!busy || !cur || next.length < 8 || next !== again}>
            Change password
          </button>
        </div>
        <p className="text-[0.875rem] text-muted">Changing it signs out every browser, including this one.</p>
      </form>
    </Section>
  );
}

export default function SettingsPage({ onPasswordChanged }: { onPasswordChanged: () => void }) {
  const { data, error, reload, setData } = usePoll<LabSettings>("/api/settings", 600000);
  const [key, setKey] = useState(0);
  useEffect(() => setKey((k) => k + 1), [data?.plug.host, data?.plug.has_password]);
  return (
    <div>
      <PageHead title="Settings" />
      <ErrorLine text={error} />
      {data && (
        <div className="grid max-w-3xl gap-5">
          <LabForm s={data} onSaved={setData} />
          <PlugForm key={key} s={data} onSaved={reload} />
          <LiveForm />
          <PasswordForm onChanged={onPasswordChanged} />
        </div>
      )}
    </div>
  );
}
