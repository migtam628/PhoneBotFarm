import { useCallback, useEffect, useRef, useState } from "react";

export type PhoneState = "device" | "unauthorized" | "offline" | "no-permissions" | "missing" | string;

export interface Phone {
  serial: string;
  label: string;
  port: string;
  state: PhoneState;
  model: string;
  android: string;
  battery: number | null;
  temp: number | null;
  temp_level: "ok" | "warm" | "hot" | "unknown";
  hint: string;
  has_thumb: boolean;
  busy?: boolean;
}

export interface PhonesSummary {
  ready: number;
  expected: number;
  seen: number;
  mapped: number;
  hottest: number | null;
  avg_battery: number | null;
  warn: number;
  problems: number;
  temp_warn: number;
  temp_unplug: number;
}

export interface PhonesData {
  phones: Phone[];
  summary: PhonesSummary;
  time: number;
}

export interface ActionResult {
  serial: string;
  ok: boolean;
  message: string;
}

export interface Job {
  id: string;
  script: string;
  serials: string[];
  status: "running" | "ok" | "failed" | "stopped" | "interrupted";
  started: number;
  ended: number | null;
  exit_code: number | null;
  /** The script doesn't read PF_SERIALS, so it ran on every phone. */
  all_phones?: boolean;
}

export interface Script {
  name: string;
  size: number;
  modified: number;
  /** Reads PF_SERIALS, so it can run on just the phones you pick. */
  picks_phones: boolean;
}

export interface MappingState {
  phase: "idle" | "unplug" | "replug" | "review" | "saved";
  port?: number;
  first?: number;
  last?: number;
  message?: string;
  assignments?: { port: number; label: string; serial: string; model: string }[];
}

export interface HealthData {
  phones: string[];
  temp: Record<string, number>[];
  battery: Record<string, number>[];
  alerts: { time: number | null; message: string }[];
  last_run: number | null;
}

export interface HostInfo {
  platform?: "linux" | "mac" | "windows";
  hostname: string;
  lan_ip: string;
  uptime: number | null;
  load: number[];
  cpus: number;
  memory: { total?: number; used?: number };
  disk: { total: number; used: number };
  cpu_temp: number | null;
  adb_version: string;
  scrcpy_server?: string;
  services: { unit: string; name: string; state: string }[];
  stf: { installed: boolean; supported?: boolean; compose?: boolean; error?: string; containers: { name: string; state: string; status: string }[]; url?: string };
  tailscale: { installed: boolean; connected?: boolean; ip?: string };
}

export interface PowerStatus {
  configured: boolean;
  host?: string;
  alias?: string;
  model?: string;
  on?: boolean;
  energy?: { current_consumption?: number | null; consumption_today?: number | null; voltage?: number | null };
}

export interface LabSettings {
  expected: number;
  temp_warn: number;
  temp_unplug: number;
  alert_url: string;
  pf_dir: string;
  user: string;
  plug: { host: string; username: string; has_password: boolean };
  conf_path?: string;
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

let onSignedOut: () => void = () => {};
export function setSignedOutHandler(fn: () => void) {
  onSignedOut = fn;
}

export async function api<T = unknown>(path: string, opts: { method?: string; body?: unknown; form?: FormData } = {}): Promise<T> {
  const method = opts.method ?? (opts.body !== undefined || opts.form ? "POST" : "GET");
  const headers: Record<string, string> = { "X-PF-Request": "1" };
  let body: BodyInit | undefined;
  if (opts.form) body = opts.form;
  else if (opts.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(opts.body);
  }
  const res = await fetch(path, { method, headers, body, credentials: "same-origin" });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    if (res.status === 401 && path !== "/api/login") onSignedOut();
    let msg = data?.detail;
    if (Array.isArray(msg)) msg = msg.map((d: { msg?: string }) => d.msg).join("; ");
    throw new ApiError(res.status, typeof msg === "string" ? msg : `Request failed (${res.status})`);
  }
  return data as T;
}

/** Fetch now and then every `ms`, pausing while the tab is hidden. */
export function usePoll<T>(path: string | null, ms: number) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string>("");
  const timer = useRef<number | undefined>(undefined);
  const live = useRef(true);

  const load = useCallback(async () => {
    if (!path) return;
    try {
      const d = await api<T>(path);
      if (live.current) {
        setData(d);
        setError("");
      }
    } catch (e) {
      if (live.current) setError((e as Error).message);
    }
  }, [path]);

  useEffect(() => {
    live.current = true;
    if (!path) return;
    let stopped = false;
    const tick = async () => {
      if (!document.hidden) await load();
      if (!stopped) timer.current = window.setTimeout(tick, ms);
    };
    tick();
    return () => {
      stopped = true;
      live.current = false;
      window.clearTimeout(timer.current);
    };
  }, [path, ms, load]);

  return { data, error, reload: load, setData };
}

export const phoneName = (p: { label: string; serial: string }) => p.label || p.serial;

export function ago(ts: number | null | undefined): string {
  if (!ts) return "never";
  const s = Math.max(0, Date.now() / 1000 - ts);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  const d = Math.floor(s / 86400);
  return `${d} ${d === 1 ? "day" : "days"} ago`;
}

export function bytes(n: number | undefined): string {
  if (!n) return "0";
  const u = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  while (n >= 1024 && i < u.length - 1) {
    n /= 1024;
    i++;
  }
  return `${n.toFixed(i >= 3 ? 1 : 0)} ${u[i]}`;
}

export function duration(sec: number | null | undefined): string {
  if (sec == null) return "";
  const d = Math.floor(sec / 86400);
  const h = Math.floor((sec % 86400) / 3600);
  const m = Math.floor((sec % 3600) / 60);
  if (d) return `${d} d ${h} h`;
  if (h) return `${h} h ${m} min`;
  if (m) return `${m} min ${Math.floor(sec % 60)} s`;
  return `${Math.max(1, Math.round(sec))} s`;
}

export interface AppBuild {
  file: string;
  package: string;
  version_code: number | null;
  version_name: string | null;
  label: string;
  sha256: string;
  size: number;
  fetched: number;
  origin: string;
  release?: string;
  asset?: string;
  published?: string | null;
}

export type AppPhoneState = "" | "current" | "installing" | "failed" | "waiting" | "newer";

export interface AppPhone {
  serial: string;
  label: string;
  phone_state: PhoneState;
  busy: boolean;
  state: AppPhoneState;
  version: string;
  message: string;
  at: number | null;
}

export interface AppSource {
  name: string;
  source: "github" | "url" | "upload";
  repo: string;
  asset: string;
  prereleases: boolean;
  url: string;
  auto: boolean;
}

export interface LabApp extends AppSource {
  id: string;
  current: AppBuild | null;
  check: { at: number | null; ok: boolean | null; message: string | null };
  activity: string;
  phones: AppPhone[];
}

export interface AppsData {
  apps: LabApp[];
  poll_minutes: number;
  has_token: boolean;
}

export interface TestFlow {
  file: string;
  name: string;
  app_id: string;
  tags: string[];
  size: number;
  modified: number;
}

export type RunStatus = "running" | "passed" | "failed" | "error" | "stopped" | "interrupted";
export type RunPhoneStatus = "queued" | "updating" | "running" | "passed" | "failed" | "error" | "stopped" | "interrupted";

export interface RunSummary {
  flows: number;
  passed: number;
  failed: number;
  /** Flow name → labels of the phones it failed on. */
  failures: Record<string, string[]>;
  errors: number;
}

export interface TestRunRow {
  id: string;
  status: RunStatus;
  started: number;
  ended: number | null;
  trigger: string;
  summary: RunSummary | null;
  flows: string[];
  tested: string;
  message: string | null;
  phones: number;
}

export interface FlowResult {
  name: string;
  status: "passed" | "failed" | "skipped";
  time: number;
  message: string;
}

export interface RunPhone {
  label: string;
  status: RunPhoneStatus;
  message: string;
  /** Package → version on the phone when the tests ran. */
  apps: Record<string, string>;
  started: number | null;
  ended: number | null;
  flows: FlowResult[];
  files: { log?: string; report?: string; logcat?: string; shots?: string[]; videos?: string[] };
}

export interface TestRun extends Omit<TestRunRow, "phones"> {
  tags: string;
  env_keys: string[];
  app_ids: string[];
  options: { update_apps?: boolean; video?: boolean; logcat?: boolean };
  phones: Record<string, RunPhone>;
}

export interface TestsData {
  maestro: { installed: boolean; path: string; version: string };
  settings: { parallel: number; timeout_minutes: number };
  flows: TestFlow[];
  flows_dir: string;
  runs: TestRunRow[];
  running: boolean;
}

export type ScheduleKind = "tests" | "job";

export interface ScheduleLast {
  /** The day and time slot it ran for, e.g. "2026-12-04 02:00", or "now …" for Run now. */
  key: string;
  at: number;
  status: "starting" | "error" | RunStatus;
  message: string;
  run_id?: string | null;
  job_id?: string | null;
}

export interface Schedule {
  id: string;
  name: string;
  kind: ScheduleKind;
  /** 0 = Monday … 6 = Sunday */
  days: number[];
  /** "HH:MM", 24-hour, in tz */
  time: string;
  tz: string;
  enabled: boolean;
  /** Empty: every phone that's ready and free at the time. */
  serials: string[];
  flows: string[];
  tags: string;
  env: Record<string, string>;
  update_apps: boolean;
  video: boolean;
  logcat: boolean;
  script: string;
  created: number;
  last: ScheduleLast | null;
  when: string;
  next: number | null;
}
