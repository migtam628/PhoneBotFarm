import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import type { Phone } from "../api";

export function Tape({ phone, size = "md" }: { phone: { label: string; serial: string }; size?: "sm" | "md" | "lg" }) {
  const cls = size === "lg" ? "text-2xl" : size === "sm" ? "text-[0.8rem]" : "text-base";
  if (!phone.label)
    return (
      <span className={`tape blank ${cls}`} title="Not labeled yet">
        {phone.serial}
      </span>
    );
  return <span className={`tape ${cls}`}>{phone.label}</span>;
}

const STATE_TEXT: Record<string, string> = {
  device: "Ready",
  unauthorized: "Needs Allow",
  offline: "Offline",
  "no-permissions": "No USB permission",
  missing: "Missing",
};

export function stateText(p: Phone) {
  if (p.state === "device" && p.temp_level === "hot") return "Too hot";
  if (p.state === "device" && p.temp_level === "warm") return "Warm";
  if (p.state === "device" && p.busy) return "Running a job";
  return STATE_TEXT[p.state] ?? p.state;
}

export function stateColor(p: Phone) {
  if (p.state !== "device") return p.state === "missing" ? "var(--color-gone)" : "var(--color-warn)";
  if (p.temp_level === "hot") return "var(--color-hot)";
  if (p.temp_level === "warm") return "var(--color-warn)";
  return "var(--color-ok)";
}

export function Dot({ color, className = "" }: { color: string; className?: string }) {
  return <span aria-hidden className={`inline-block size-2.5 shrink-0 rounded-full ${className}`} style={{ background: color }} />;
}

export function Battery({ level }: { level: number | null }) {
  if (level == null) return <span className="text-muted">–</span>;
  const color = level <= 15 ? "var(--color-hot)" : level <= 30 ? "var(--color-warn)" : "var(--color-ink)";
  return (
    <span className="inline-flex items-center gap-1.5" title={`Battery ${level}%`}>
      <svg width="18" height="10" viewBox="0 0 18 10" aria-hidden>
        <rect x="0.75" y="0.75" width="14.5" height="8.5" rx="1.5" fill="none" stroke="currentColor" strokeWidth="1.5" />
        <rect x="16" y="3" width="1.75" height="4" rx="0.5" fill="currentColor" />
        <rect x="2.25" y="2.25" width={Math.max(0.5, (11.5 * level) / 100)} height="5.5" rx="0.5" fill={color} />
      </svg>
      <span className="reading">{level}%</span>
    </span>
  );
}

export function Temp({ value, level }: { value: number | null; level: string }) {
  if (value == null) return <span className="text-muted">–</span>;
  const color = level === "hot" ? "var(--color-hot)" : level === "warm" ? "var(--color-warn)" : undefined;
  return (
    <span className="reading" style={{ color }} title="Battery temperature">
      {value.toFixed(1)} °C
    </span>
  );
}

// ---------- toasts ----------
type Toast = { id: number; text: string; kind: "ok" | "error" };
const ToastCtx = createContext<(text: string, kind?: "ok" | "error") => void>(() => {});
export const useToast = () => useContext(ToastCtx);

export function ToastHost({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Toast[]>([]);
  const next = useRef(1);
  const push = useCallback((text: string, kind: "ok" | "error" = "ok") => {
    const id = next.current++;
    setItems((xs) => [...xs, { id, text, kind }]);
    window.setTimeout(() => setItems((xs) => xs.filter((x) => x.id !== id)), kind === "error" ? 8000 : 4000);
  }, []);
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div className="pointer-events-none fixed inset-x-0 bottom-20 z-50 flex flex-col items-center gap-2 px-4 md:bottom-6" aria-live="polite">
        {items.map((t) => (
          <div
            key={t.id}
            className={`pointer-events-auto max-w-lg rounded-md px-4 py-2.5 text-[0.95rem] font-medium shadow-lg ${
              t.kind === "error" ? "bg-hot text-white" : "bg-ink text-white"
            }`}
          >
            {t.text}
          </div>
        ))}
      </div>
    </ToastCtx.Provider>
  );
}

/** Run an async action with a busy flag and a toast for the result. */
export function useAction() {
  const toast = useToast();
  const [busy, setBusy] = useState<string>("");
  const run = useCallback(
    async <T,>(key: string, fn: () => Promise<T>, okText?: (r: T) => string | undefined) => {
      setBusy(key);
      try {
        const r = await fn();
        const msg = okText ? okText(r) : (r as { message?: string })?.message;
        if (msg) toast(msg);
        return r;
      } catch (e) {
        toast((e as Error).message, "error");
        return undefined;
      } finally {
        setBusy("");
      }
    },
    [toast],
  );
  return { busy, run };
}

export function Modal({ title, onClose, children, wide }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    ref.current?.focus();
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div className="fixed inset-0 z-40 flex items-end justify-center bg-ink/40 p-0 sm:items-center sm:p-6" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div
        ref={ref}
        tabIndex={-1}
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className={`max-h-[92vh] w-full overflow-auto rounded-t-xl bg-panel p-5 shadow-2xl outline-none sm:rounded-xl ${wide ? "sm:max-w-2xl" : "sm:max-w-md"}`}
      >
        <div className="mb-4 flex items-start justify-between gap-4">
          <h2 className="text-xl font-semibold">{title}</h2>
          <button className="btn small" onClick={onClose}>
            Close
          </button>
        </div>
        {children}
      </div>
    </div>
  );
}

/** A button that asks "Are you sure?" inline before doing something disruptive. */
export function ConfirmButton({ label, confirm, onConfirm, disabled, className = "" }: { label: string; confirm: string; onConfirm: () => void; disabled?: boolean; className?: string }) {
  const [asking, setAsking] = useState(false);
  if (!asking)
    return (
      <button className={`btn ${className}`} disabled={disabled} onClick={() => setAsking(true)}>
        {label}
      </button>
    );
  return (
    <span className="inline-flex flex-wrap items-center gap-2">
      <button
        className="btn danger"
        onClick={() => {
          setAsking(false);
          onConfirm();
        }}
      >
        {confirm}
      </button>
      <button className="btn" onClick={() => setAsking(false)}>
        Cancel
      </button>
    </span>
  );
}

export function PageHead({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <h1 className="text-[1.75rem] leading-tight font-semibold">{title}</h1>
      {children && <div className="flex flex-wrap items-center gap-2">{children}</div>}
    </div>
  );
}

export function Section({ title, children, aside }: { title: string; children: ReactNode; aside?: ReactNode }) {
  return (
    <section className="rounded-lg border border-line bg-panel p-4 sm:p-5">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-lg font-semibold">{title}</h2>
        {aside}
      </div>
      {children}
    </section>
  );
}

export function ErrorLine({ text }: { text: string }) {
  if (!text) return null;
  return <p className="mb-4 rounded-md border border-hot/30 bg-hot/10 px-3 py-2 text-hot">{text}</p>;
}

export function Check({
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

/** NAME=value lines (blank lines and # comments skipped) into an object. */
export function parseEnv(text: string): Record<string, string> {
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
