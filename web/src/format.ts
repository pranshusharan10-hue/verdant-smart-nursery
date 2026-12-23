export const ZONE_ORDER = ["tomato", "aloe", "mint", "orchid"] as const;

export const ZONE_META: Record<string, { label: string; species: string; note: string }> = {
  tomato: { label: "Tomato", species: "Solanum lycopersicum", note: "Moderate-high moisture bay" },
  aloe: { label: "Aloe", species: "Aloe vera", note: "Dry succulent bay" },
  mint: { label: "Mint", species: "Mentha spicata", note: "High moisture herb bay" },
  orchid: { label: "Orchid", species: "Phalaenopsis", note: "Balanced epiphyte bay" },
};

export function zoneLabel(zone: string): string {
  return ZONE_META[zone]?.label ?? zone.charAt(0).toUpperCase() + zone.slice(1);
}

export function formatUtcTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const ms = Date.parse(iso);
  if (Number.isNaN(ms)) return "—";
  return new Date(ms).toISOString().slice(11, 19) + " UTC";
}

export function formatUtcDateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const ms = Date.parse(iso);
  if (Number.isNaN(ms)) return "—";
  return new Date(ms).toISOString().replace("T", " ").slice(0, 19) + " UTC";
}

export function formatShortClock(iso: string | null | undefined): string {
  if (!iso) return "";
  const ms = Date.parse(iso);
  if (Number.isNaN(ms)) return "";
  return new Date(ms).toISOString().slice(11, 19);
}

export function formatAge(ageSeconds: number): string {
  if (!Number.isFinite(ageSeconds)) return "—";
  if (ageSeconds < 1) return "<1s ago";
  if (ageSeconds < 60) return `${Math.round(ageSeconds)}s ago`;
  const mins = Math.floor(ageSeconds / 60);
  const secs = Math.round(ageSeconds % 60);
  return mins < 60 ? `${mins}m ${secs}s ago` : `${Math.floor(mins / 60)}h ${mins % 60}m ago`;
}

export function formatNumber(value: number | null | undefined, digits = 1, unit = ""): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  return `${value.toFixed(digits)}${unit}`;
}

export function humanizeCode(code: string | null | undefined): string {
  if (!code) return "—";
  return code
    .replace(/_/g, " ")
    .replace(/\b\w/g, (ch) => ch.toUpperCase());
}

export function formatAlertType(type: string): string {
  switch (type) {
    case "timeout_lock":
      return "Timeout lockout";
    case "invalid_soil":
      return "Invalid soil reading";
    case "stuck_soil":
      return "Stuck soil reading";
    case "high_temp":
      return "High temperature";
    case "mq135_trend":
      return "MQ-135 trend";
    case "stale":
      return "Telemetry stale";
    case "motion":
      return "Motion detected";
    case "recovery_summary":
      return "Blackout recovery";
    default:
      return humanizeCode(type);
  }
}

export function formatLightReason(reason: string | undefined): string {
  switch (reason) {
    case "daytime_low_light":
      return "Daytime low light";
    case "daytime_bright":
      return "Sufficient daylight";
    case "night_off":
      return "Night schedule off";
    default:
      return humanizeCode(reason);
  }
}

export function formatPumpReason(reason: string | undefined): string {
  switch (reason) {
    case "watering":
      return "Auto watering";
    case "manual_watering":
      return "Manual watering";
    case "manual_off":
      return "Manual off";
    case "idle":
      return "Idle (within band)";
    case "invalid_soil":
      return "Halted: invalid soil";
    case "timeout_lock":
      return "Locked: run timeout";
    default:
      return humanizeCode(reason);
  }
}

export function compareZones(a: string, b: string): number {
  const ia = ZONE_ORDER.indexOf(a as (typeof ZONE_ORDER)[number]);
  const ib = ZONE_ORDER.indexOf(b as (typeof ZONE_ORDER)[number]);
  if (ia !== -1 && ib !== -1) return ia - ib;
  if (ia !== -1) return -1;
  if (ib !== -1) return 1;
  return a.localeCompare(b);
}
