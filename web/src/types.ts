export type NavPage =
  | "overview"
  | "zones"
  | "analytics"
  | "automation"
  | "alerts"
  | "lab";

export type ZoneMode = "auto" | "off" | "manual";
export type FaultKind = "invalid_soil" | "stuck_soil" | "no_flow" | "motion" | "high_temp" | "mq135_trend";
export type AlertSeverity = "info" | "warning" | "critical";
export type AlertState = "active" | "cleared" | "event";
export type CommandStatus =
  | "pending"
  | "applied"
  | "rejected"
  | "expired"
  | "failed";

export interface RecoverySummary {
  blackout_started_at?: string | null;
  blackout_ended_at?: string | null;
  suppressed_ticks?: number;
  suppressed_commands?: number;
  decisions?: string[];
  locked?: boolean;
  reason?: string;
}

export interface TelemetryReading {
  id: number;
  schema_version: number;
  device_id: string;
  zone: string;
  boot_id: string;
  seq: number;
  source: string;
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
  mode?: ZoneMode;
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
  recovery_summary?: RecoverySummary | null;
}

export interface ActiveAlertSummary {
  id: number;
  alert_type: string;
  severity: AlertSeverity;
  message: string;
  details: Record<string, unknown>;
  recorded_at: string;
}

export interface ZoneSnapshot {
  device_id: string;
  zone: string;
  last_seen_at: string;
  age_seconds: number;
  stale: boolean;
  active_alerts: ActiveAlertSummary[];
  latest: TelemetryReading;
}

export interface AlertEvent {
  id: number;
  zone: string;
  device_id: string;
  alert_type: string;
  severity: AlertSeverity;
  state: AlertState;
  message: string;
  details: Record<string, unknown>;
  recorded_at: string;
  created_at: string;
}

export interface CommandRecord {
  command_id: string;
  device_id: string;
  zone: string;
  action: string;
  params: Record<string, unknown>;
  status: CommandStatus;
  reason: string | null;
  duplicate_count: number;
  issued_at: string;
  expires_at: string;
  acked_at: string | null;
  ack_payload: Record<string, unknown> | null;
  duplicate?: boolean;
}

export interface HealthResponse {
  status: "ok" | "degraded";
  source: string;
  db_connected: boolean;
  mqtt_connected: boolean;
  writer_alive: boolean;
  monitor_alive?: boolean;
  ws_clients?: number;
  queue_depth: number;
  queue_maxsize: number;
  stale_after_seconds: number;
  counters: Record<string, number>;
  total_rows: number | null;
  device_count: number | null;
}

export interface ZonesResponse {
  source: string;
  stale_after_seconds: number;
  count: number;
  zones: ZoneSnapshot[];
}

export interface HistoryResponse {
  source: string;
  zone: string;
  count: number;
  limit: number;
  has_more: boolean;
  items: TelemetryReading[];
}

export interface AlertsResponse {
  has_more: boolean;
  next_before_id: number | null;
  source: string;
  zone: string | null;
  active_only: boolean;
  count: number;
  items: AlertEvent[];
}

export interface CommandsResponse {
  source: string;
  zone: string;
  count: number;
  items: CommandRecord[];
}

export type CommandRequestBody =
  | { action: "auto"; params?: Record<string, never>; ttl_seconds?: number; command_id?: string }
  | { action: "off"; params?: Record<string, never>; ttl_seconds?: number; command_id?: string }
  | { action: "manual_water"; params: { duration_seconds: number }; ttl_seconds?: number; command_id?: string }
  | { action: "set_thresholds"; params: { low: number; high: number }; ttl_seconds?: number; command_id?: string }
  | { action: "set_rain"; params: { enabled: boolean }; ttl_seconds?: number; command_id?: string }
  | { action: "set_fault"; params: { fault: "none" } | { fault: FaultKind; enabled: boolean }; ttl_seconds?: number; command_id?: string }
  | { action: "blackout"; params: { duration_seconds: number }; ttl_seconds?: number; command_id?: string }
  | { action: "set_soil"; params: { soil_percent: number }; ttl_seconds?: number; command_id?: string }
  | { action: "reset"; params?: { clear_faults?: boolean }; ttl_seconds?: number; command_id?: string };

export type DemoRunStatus = "idle" | "running" | "passed" | "failed" | "restoring" | "restored";
export type DemoStepStatus = "pending" | "running" | "pass" | "fail";

export interface DemoStep {
  id: string;
  label: string;
  expected: string;
  observed: string | null;
  status: DemoStepStatus;
  started_at: string | null;
  completed_at: string | null;
}

export interface DemoStatus {
  source: string;
  run_id: string | null;
  zone: string;
  status: DemoRunStatus;
  summary: "PASS" | "FAIL" | null;
  started_at: string | null;
  finished_at: string | null;
  restore_available: boolean;
  saved_snapshot: Record<string, unknown> | null;
  failure_explanation: string | null;
  steps: DemoStep[];
  evidence: Record<string, unknown>;
}

export type WsConnectionState = "connecting" | "live" | "reconnecting" | "offline";

export interface WsEnvelope {
  type: "snapshot" | "telemetry" | "alert" | "command" | "demo" | "status" | "heartbeat";
  id?: number;
  replayed?: boolean;
  data: Record<string, unknown>;
}

export interface IrrigationControllerMetrics {
  controller: "threshold" | "fixed";
  simulated_volume_l: number;
  pump_runtime_ticks: number;
  pump_cycles: number;
  ticks_below_target: number;
  pct_time_below_target: number;
  mean_soil_percent: number;
  min_soil_percent: number;
  max_soil_percent: number;
}

export interface IrrigationZoneComparison {
  zone: string;
  low_threshold: number;
  high_threshold: number;
  initial_soil_percent: number;
  threshold: IrrigationControllerMetrics;
  fixed: IrrigationControllerMetrics;
  delta: {
    volume_l: number;
    volume_percent_diff: number | null;
    runtime_ticks: number;
    runtime_percent_diff: number | null;
    ticks_below_target: number;
    below_target_percent_diff: number | null;
  };
  persisted_simulated_usage: {
    total_readings: number;
    pump_on_ticks: number;
    pump_cycles: number;
    invalid_soil_readings: number;
    simulated_volume_l: number;
  };
}

export interface IrrigationAnalyticsResponse {
  source: string;
  disclaimer: string;
  assumptions: {
    seed_scheme: string;
    ticks: number;
    simulated_days: number;
    flow_l_per_tick: number;
    rain_probability: number;
    schedule_period_ticks: number;
    schedule_run_ticks: number;
    water_step_percent_per_tick: number;
    rain_step_percent_per_tick: number;
    max_ticks_interlock: number;
  };
  zones: IrrigationZoneComparison[];
}
