import { expect, Page } from "@playwright/test";
import { execFileSync } from "node:child_process";

export const API_URL = process.env.QA_API_URL ?? "http://127.0.0.1:28000";
export const QA_PROJECT = process.env.QA_PROJECT ?? "verdant-qa";
export const QA_ENV_FILE = process.env.QA_ENV_FILE ?? "qa/qa.env";
export const QA_COMPOSE_FILE = process.env.QA_COMPOSE_FILE ?? "compose.yaml";
export const ALL_ZONES = ["tomato", "aloe", "mint", "orchid"] as const;
export const DEFAULT_THRESHOLDS: Record<string, { low: number; high: number }> = {
  tomato: { low: 35, high: 55 },
  aloe: { low: 15, high: 32 },
  mint: { low: 48, high: 69 },
  orchid: { low: 38, high: 60 },
};

export interface ZoneApiItem {
  device_id: string;
  zone: string;
  last_seen_at: string;
  age_seconds: number;
  stale: boolean;
  active_alerts: Array<{
    id: number;
    alert_type: string;
    severity: string;
    message: string;
    recorded_at: string;
  }>;
  latest: {
    id: number;
    seq: number;
    timestamp: string;
    received_at: string;
    temperature_c: number;
    humidity_percent: number;
    ldr_raw: number;
    mq135_raw: number;
    pir_state: boolean;
    soil_percent: number | null;
    pump_on: boolean;
    reason: string;
    mode?: string;
    locked?: boolean;
    rain?: boolean;
    grow_light_on?: boolean;
    grow_light_reason?: string;
    faults?: string[];
    soil_stuck?: boolean;
    high_temp_warning?: boolean;
    mq135_trend_warning?: boolean;
    mq135_baseline?: number;
    low_threshold?: number;
    high_threshold?: number;
    manual_remaining_seconds?: number;
    recovery_summary?: Record<string, unknown> | null;
  };
}

export interface CommandApiItem {
  command_id: string;
  zone: string;
  action: string;
  params: Record<string, unknown>;
  status: string;
  reason: string | null;
  duplicate_count: number;
  issued_at: string;
  expires_at: string;
  acked_at: string | null;
}

export async function apiGet<T>(path: string): Promise<{ status: number; body: T }> {
  const res = await fetch(`${API_URL}${path}`, { headers: { Accept: "application/json" } });
  const body = (await res.json()) as T;
  return { status: res.status, body };
}

export async function apiPost<T>(path: string, payload: unknown): Promise<{ status: number; body: T }> {
  const res = await fetch(`${API_URL}${path}`, {
    method: "POST",
    headers: { Accept: "application/json", "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const body = (await res.json()) as T;
  return { status: res.status, body };
}

export function qaPsql(sql: string): string {
  if (QA_PROJECT === "smart-nursery") {
    throw new Error("Refusing to query user's smart-nursery DB from QA helper");
  }
  return execFileSync(
    "docker",
    [
      "compose",
      "-p",
      QA_PROJECT,
      "--env-file",
      QA_ENV_FILE,
      "-f",
      QA_COMPOSE_FILE,
      "exec",
      "-T",
      "db",
      "psql",
      "-U",
      "nursery",
      "-d",
      "nursery",
      "-t",
      "-A",
      "-c",
      sql,
    ],
    { encoding: "utf-8" },
  ).trim();
}

export function qaBrokerCmd(action: "stop" | "start" | "restart"): string {
  if (QA_PROJECT === "smart-nursery") {
    throw new Error("Refusing to stop/restart user's smart-nursery broker from QA helper");
  }
  return execFileSync(
    "docker",
    [
      "compose",
      "-p",
      QA_PROJECT,
      "--env-file",
      QA_ENV_FILE,
      "-f",
      QA_COMPOSE_FILE,
      action,
      "broker",
    ],
    { encoding: "utf-8" },
  ).trim();
}

export function qaBrokerPub(topic: string, message: string): void {
  if (QA_PROJECT === "smart-nursery") {
    throw new Error("Refusing to publish to user's smart-nursery broker from QA helper");
  }
  execFileSync(
    "docker",
    [
      "compose",
      "-p",
      QA_PROJECT,
      "--env-file",
      QA_ENV_FILE,
      "-f",
      QA_COMPOSE_FILE,
      "exec",
      "-T",
      "broker",
      "mosquitto_pub",
      "-h",
      "127.0.0.1",
      "-p",
      "1883",
      "-t",
      topic,
      "-q",
      "1",
      "-m",
      message,
    ],
    { encoding: "utf-8" },
  );
}

export async function sendCommandAndWait(
  zone: string,
  payload: Record<string, unknown>,
  timeoutMs = 12_000,
): Promise<CommandApiItem> {
  const { status, body } = await apiPost<CommandApiItem>(`/api/zones/${zone}/commands`, payload);
  if (status !== 202 && status !== 200) {
    throw new Error(`Command POST failed (${status}): ${JSON.stringify(body)}`);
  }
  const deadline = Date.now() + timeoutMs;
  let last = body;
  while (Date.now() < deadline) {
    const check = await apiGet<CommandApiItem>(`/api/zones/${zone}/commands/${body.command_id}`);
    last = check.body;
    if (last.status !== "pending") return last;
    await new Promise((r) => setTimeout(r, 250));
  }
  return last;
}

export async function restoreZone(zone: string): Promise<void> {
  const t = DEFAULT_THRESHOLDS[zone];
  await sendCommandAndWait(zone, { action: "reset", params: { clear_faults: true } }).catch(() => null);
  await sendCommandAndWait(zone, { action: "set_rain", params: { enabled: false } }).catch(() => null);
  await sendCommandAndWait(zone, { action: "auto", params: {} }).catch(() => null);
  if (t) {
    await sendCommandAndWait(zone, { action: "set_thresholds", params: { low: t.low, high: t.high } }).catch(() => null);
  }
}

export async function waitForZoneCondition(
  zone: string,
  predicate: (z: ZoneApiItem) => boolean,
  timeoutMs = 15_000,
  label = "zone condition",
): Promise<ZoneApiItem> {
  const deadline = Date.now() + timeoutMs;
  let last: ZoneApiItem | undefined;
  while (Date.now() < deadline) {
    const { body } = await apiGet<{ zones: ZoneApiItem[] }>("/api/zones");
    last = body.zones.find((z) => z.zone === zone);
    if (last && predicate(last)) return last;
    await new Promise((r) => setTimeout(r, 500));
  }
  throw new Error(`Timed out waiting for ${label} on ${zone}. Last: ${JSON.stringify(last?.latest)}`);
}

export function attachErrorCollectors(page: Page) {
  const consoleErrors: string[] = [];
  const pageErrors: string[] = [];
  const failedRequests: string[] = [];

  page.on("console", (msg) => {
    if (msg.type() === "error") consoleErrors.push(msg.text());
  });
  page.on("pageerror", (err) => {
    pageErrors.push(err.message);
  });
  page.on("response", (res) => {
    if (res.status() >= 400 && !res.url().includes("/api/zones/")) {
      failedRequests.push(`${res.status()} ${res.url()}`);
    } else if (res.status() >= 500) {
      failedRequests.push(`${res.status()} ${res.url()}`);
    }
  });
  return { consoleErrors, pageErrors, failedRequests };
}

export async function openApp(page: Page, hash = "overview"): Promise<void> {
  await page.goto(`/#${hash}`);
  await expect(page.getByText("SIMULATED", { exact: true })).toBeVisible();
  if (hash === "alerts") {
    await expect(page.getByText("Alert history")).toBeVisible();
  } else {
    await expect(page.getByRole("tab", { name: /Tomato/i }).first()).toBeVisible();
  }
}

export async function waitForLiveWs(page: Page): Promise<void> {
  await expect(page.getByRole("status").filter({ hasText: /^Live$/ })).toBeVisible({ timeout: 15_000 });
}

export async function clickNav(page: Page, name: string): Promise<void> {
  await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: new RegExp(`^${name}`) }).click();
}
