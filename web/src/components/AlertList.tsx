import { Activity, AlertTriangle, CheckCircle2, Info, Lock } from "lucide-react";
import { formatAlertType, formatUtcDateTime, zoneLabel } from "../format";
import type { AlertEvent } from "../types";
import { Pill, SeverityBadge } from "./StatusBadges";

export function AlertList({
  alerts,
  emptyLabel = "No alert transitions recorded.",
  compact = false,
}: {
  alerts: AlertEvent[];
  emptyLabel?: string;
  compact?: boolean;
}) {
  if (alerts.length === 0) {
    return (
      <div className="rounded-lg border border-dashed border-[#D1C9BA] bg-[#FBF9F5] px-4 py-8 text-center text-sm text-[#6C7066]">
        {emptyLabel}
      </div>
    );
  }

  return (
    <ul className="divide-y divide-[#F0EDE5]">
      {alerts.map((alert) => {
        const Icon =
          alert.state === "cleared"
            ? CheckCircle2
            : alert.alert_type === "timeout_lock"
              ? Lock
              : alert.alert_type === "motion"
                ? Activity
                : alert.severity === "info"
                  ? Info
                  : AlertTriangle;

        const iconColor =
          alert.state === "cleared"
            ? "text-[#1C462F]"
            : alert.severity === "critical"
              ? "text-[#991B1B]"
              : alert.severity === "warning"
                ? "text-[#92400E]"
                : "text-[#475569]";

        const details = alert.details ?? {};
        const showRecovery = alert.alert_type === "recovery_summary";

        return (
          <li key={alert.id} className={compact ? "py-2.5" : "py-3.5"}>
            <div className="flex items-start gap-3">
              <Icon className={`mt-0.5 h-4 w-4 shrink-0 ${iconColor}`} aria-hidden="true" />
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="text-sm font-medium text-[#143322]">
                    {formatAlertType(alert.alert_type)}
                  </span>
                  <Pill tone="neutral">{zoneLabel(alert.zone)}</Pill>
                  {alert.state === "cleared" ? (
                    <Pill tone="ok">Cleared</Pill>
                  ) : alert.state === "active" ? (
                    <SeverityBadge severity={alert.severity} />
                  ) : (
                    <Pill tone="info">Event</Pill>
                  )}
                </div>
                <p className="mt-0.5 text-xs text-[#4E564F]">{alert.message}</p>
                {showRecovery && !compact && (
                  <div className="mt-1.5 flex flex-wrap gap-3 rounded-md bg-[#F6F4EE] px-2.5 py-1.5 text-[11px] text-[#4E564F] tabular-nums">
                    <span>Suppressed ticks: {String(details.suppressed_ticks ?? "—")}</span>
                    <span>Suppressed commands: {String(details.suppressed_commands ?? "—")}</span>
                    <span>Locked: {String(Boolean(details.locked))}</span>
                    {Array.isArray(details.decisions) && details.decisions.length > 0 && (
                      <span>Decisions: {details.decisions.join(" → ")}</span>
                    )}
                  </div>
                )}
              </div>
              <time
                dateTime={alert.recorded_at}
                className="shrink-0 text-[11px] text-[#6C7066] tabular-nums"
              >
                {formatUtcDateTime(alert.recorded_at)}
              </time>
            </div>
          </li>
        );
      })}
    </ul>
  );
}
