import type {
  AlertsResponse,
  CommandRecord,
  CommandRequestBody,
  CommandsResponse,
  DemoStatus,
  HealthResponse,
  HistoryResponse,
  IrrigationAnalyticsResponse,
  ZonesResponse,
} from "./types";

export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

async function fetchJson<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, {
    ...init,
    headers: {
      Accept: "application/json",
      ...(init?.body ? { "Content-Type": "application/json" } : {}),
      ...init?.headers,
    },
  });
  let payload: unknown = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }
  if (!response.ok) {
    const detail =
      payload && typeof payload === "object" && "detail" in payload && typeof payload.detail === "string"
        ? payload.detail
        : payload && typeof payload === "object" && "reason" in payload && typeof payload.reason === "string"
          ? payload.reason
          : `Request failed (HTTP ${response.status})`;
    throw new ApiError(response.status, detail);
  }
  return payload as T;
}

export function getHealth(signal?: AbortSignal): Promise<HealthResponse> {
  return fetchJson<HealthResponse>("/health", { signal });
}

export function getZones(signal?: AbortSignal): Promise<ZonesResponse> {
  return fetchJson<ZonesResponse>("/api/zones", { signal });
}

export function getZoneHistory(
  zone: string,
  limit = 90,
  signal?: AbortSignal,
  range?: { since: string; until: string },
): Promise<HistoryResponse> {
  const params = new URLSearchParams({ limit: String(limit) });
  if (range) {
    params.set("since", range.since);
    params.set("until", range.until);
  }
  return fetchJson<HistoryResponse>(
    `/api/zones/${encodeURIComponent(zone)}/history?${params.toString()}`,
    { signal },
  );
}

export function getAlerts(
  opts: { zone?: string; activeOnly?: boolean; limit?: number; beforeId?: number; alertType?: string; search?: string } = {},
  signal?: AbortSignal,
): Promise<AlertsResponse> {
  const params = new URLSearchParams();
  if (opts.zone) params.set("zone", opts.zone);
  if (opts.beforeId) params.set("before_id", String(opts.beforeId));
  if (opts.alertType) params.set("alert_type", opts.alertType);
  if (opts.search) params.set("q", opts.search);
  if (opts.activeOnly) params.set("active_only", "true");
  params.set("limit", String(opts.limit ?? 120));
  return fetchJson<AlertsResponse>(`/api/alerts?${params.toString()}`, { signal });
}

export function getZoneCommands(
  zone: string,
  limit = 40,
  signal?: AbortSignal,
): Promise<CommandsResponse> {
  const params = new URLSearchParams({ limit: String(limit) });
  return fetchJson<CommandsResponse>(
    `/api/zones/${encodeURIComponent(zone)}/commands?${params.toString()}`,
    { signal },
  );
}

export function getCommand(
  zone: string,
  commandId: string,
  signal?: AbortSignal,
): Promise<CommandRecord> {
  return fetchJson<CommandRecord>(
    `/api/zones/${encodeURIComponent(zone)}/commands/${encodeURIComponent(commandId)}`,
    { signal },
  );
}

export async function postZoneCommand(
  zone: string,
  body: CommandRequestBody,
): Promise<CommandRecord> {
  return fetchJson<CommandRecord>(`/api/zones/${encodeURIComponent(zone)}/commands`, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function getDemoStatus(signal?: AbortSignal): Promise<DemoStatus> {
  return fetchJson<DemoStatus>("/api/demo/status", { signal });
}

export function startDemo(): Promise<DemoStatus> {
  return fetchJson<DemoStatus>("/api/demo/start", { method: "POST" });
}

export function restoreDemo(): Promise<DemoStatus> {
  return fetchJson<DemoStatus>("/api/demo/restore", { method: "POST" });
}

export function getIrrigationAnalytics(
  params: {
    ticks?: number;
    flowLPerTick?: number;
    rainProbability?: number;
    schedulePeriodTicks?: number;
    scheduleRunTicks?: number;
  } = {},
  signal?: AbortSignal,
): Promise<IrrigationAnalyticsResponse> {
  const qs = new URLSearchParams();
  if (params.ticks !== undefined) qs.set("ticks", String(params.ticks));
  if (params.flowLPerTick !== undefined) qs.set("flow_l_per_tick", String(params.flowLPerTick));
  if (params.rainProbability !== undefined) qs.set("rain_probability", String(params.rainProbability));
  if (params.schedulePeriodTicks !== undefined) qs.set("schedule_period_ticks", String(params.schedulePeriodTicks));
  if (params.scheduleRunTicks !== undefined) qs.set("schedule_run_ticks", String(params.scheduleRunTicks));
  return fetchJson<IrrigationAnalyticsResponse>(`/api/analytics/irrigation?${qs.toString()}`, { signal });
}

export function buildWsUrl(params: {
  sinceTelemetryId?: number;
  sinceAlertId?: number;
}): string {
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  const url = new URL(`${proto}//${window.location.host}/ws`);
  if (params.sinceTelemetryId !== undefined && params.sinceTelemetryId > 0) {
    url.searchParams.set("since_telemetry_id", String(params.sinceTelemetryId));
  }
  if (params.sinceAlertId !== undefined && params.sinceAlertId > 0) {
    url.searchParams.set("since_alert_id", String(params.sinceAlertId));
  }
  return url.toString();
}
