import { useState } from "react";
import { api } from "../api";

export default function Login({ hasPassword, passwdCommand, onSignedIn }: { hasPassword: boolean; passwdCommand: string; onSignedIn: () => void }) {
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await api("/api/login", { body: { password } });
      onSignedIn();
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center px-5">
      <form onSubmit={submit} className="w-full max-w-sm">
        <div className="mb-8 flex items-center gap-3">
          <span className="tape text-3xl">PF</span>
          <div>
            <h1 className="text-2xl leading-tight font-semibold">Phone farm</h1>
            <p className="text-muted">{location.host}</p>
          </div>
        </div>
        {hasPassword ? (
          <>
            <label htmlFor="pw" className="mb-1.5 block font-medium">
              Dashboard password
            </label>
            <input
              id="pw"
              type="password"
              autoComplete="current-password"
              autoFocus
              className="field mb-3 text-lg"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
            {error && (
              <p role="alert" className="mb-3 text-hot">
                {error}
              </p>
            )}
            <button className="btn primary w-full py-2.5 text-base" disabled={busy || !password}>
              {busy ? "Signing in" : "Sign in"}
            </button>
            <p className="mt-6 text-[0.9rem] text-muted">
              Forgot it? On the host, run <code className="rounded bg-white px-1.5 py-0.5 text-ink">{passwdCommand}</code>
            </p>
          </>
        ) : (
          <div className="rounded-lg border border-line bg-panel p-4">
            <p className="font-medium">No password is set yet.</p>
            <p className="mt-1 text-muted">
              On the host, run <code className="rounded bg-white px-1.5 py-0.5 text-ink">{passwdCommand}</code>, then reload this page.
            </p>
          </div>
        )}
      </form>
    </div>
  );
}
