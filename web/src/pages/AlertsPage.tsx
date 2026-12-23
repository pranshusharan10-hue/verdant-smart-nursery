import { useMemo, useState } from "react";
import { ZONE_ORDER, formatAlertType, zoneLabel } from "../format";
import type { AlertEvent, ZoneSnapshot } from "../types";
import { AlertList } from "../components/AlertList";

export function AlertsPage({
  zones,
  alerts,
}: {
  zones: ZoneSnapshot[];
  alerts: AlertEvent[];
}) {
  const [zoneFilter, setZoneFilter] = useState<string>("all");
  const [activeOnly, setActiveOnly] = useState(false);
  const [typeFilter, setTypeFilter] = useState<string>("all");

  const activeItems = useMemo(() => {
    const out: Array<{ zone: string; alertType: string; severity: string; message: string }> = [];
    for (const z of zones) {
      const seenTypes = new Set<string>();
      for (const a of z.active_alerts) {
        seenTypes.add(a.alert_type);
        out.push({ zone: z.zone, alertType: a.alert_type, severity: a.severity, message: a.message });
      }
      if (z.stale && !seenTypes.has("stale")) {
        out.push({
          zone: z.zone,
          alertType: "stale",
          severity: "warning",
          message: `No telemetry received for ${Math.round(z.age_seconds)}s.`,
        });
      }
    }
    return out;
  }, [zones]);

  const distinctTypes = useMemo(() => {
    const s = new Set<string>(alerts.map((a) => a.alert_type));
    return Array.from(s).sort();
  }, [alerts]);

  const filtered = useMemo(() => {
    return alerts.filter((a) => {
      if (zoneFilter !== "all" && a.zone !== zoneFilter) return false;
      if (typeFilter !== "all" && a.alert_type !== typeFilter) return false;
      if (activeOnly && a.state !== "active") return false;
      return true;
    });
  }, [alerts, zoneFilter, typeFilter, activeOnly]);

  return (
    <div className="space-y-5">
      <section className="rounded-xl border border-[#E4DFD4] bg-white p-5 shadow-[0_1px_2px_rgba(20,51,34,0.04)]">
        <div className="mb-3 flex items-center justify-between">
          <div>
            <h2 className="text-sm font-semibold text-[#143322]">Currently active alerts</h2>
            <p className="text-xs text-[#6C7066]">Live state across all four simulated zones</p>
          </div>
          <span className="text-xs font-semibold text-[#143322] tabular-nums">
            {activeItems.length} active
          </span>
        </div>
        {activeItems.length === 0 ? (
          <div className="rounded-lg border border-dashed border-[#C8DED1] bg-[#F4F9F6] px-4 py-4 text-xs font-medium text-[#143322]">
            All zones healthy — no active warnings or timeout lockouts.
          </div>
        ) : (
          <ul className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            {activeItems.map((item, idx) => (
              <li
                key={`${item.zone}-${item.alertType}-${idx}`}
                className={[
                  "rounded-lg border px-3 py-2.5 text-xs",
                  item.severity === "critical"
                    ? "border-[#F5B7B7] bg-[#FEE2E2] text-[#991B1B]"
                    : "border-[#F5D08A] bg-[#FEF3C7] text-[#92400E]",
                ].join(" ")}
              >
                <div className="font-semibold">
                  {zoneLabel(item.zone)} · {formatAlertType(item.alertType)}
                </div>
                <div className="mt-0.5 opacity-90">{item.message}</div>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="rounded-xl border border-[#E4DFD4] bg-white p-5 shadow-[0_1px_2px_rgba(20,51,34,0.04)]">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold text-[#143322]">Alert history</h2>
            <p className="text-xs text-[#6C7066]">
              Showing {filtered.length} of {alerts.length} loaded events
              {alerts.length >= 150 ? " (latest loaded window)" : ""}
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2 text-xs">
            <label className="sr-only" htmlFor="alert-zone-filter">Filter by zone</label>
            <select
              id="alert-zone-filter"
              value={zoneFilter}
              onChange={(e) => setZoneFilter(e.target.value)}
              className="rounded-lg border border-[#D1C9BA] bg-white px-2.5 py-1.5 text-xs text-[#17281E] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1C462F]/40"
            >
              <option value="all">All zones</option>
              {ZONE_ORDER.map((z) => (
                <option key={z} value={z}>{zoneLabel(z)}</option>
              ))}
            </select>

            <label className="sr-only" htmlFor="alert-type-filter">Filter by alert type</label>
            <select
              id="alert-type-filter"
              value={typeFilter}
              onChange={(e) => setTypeFilter(e.target.value)}
              className="rounded-lg border border-[#D1C9BA] bg-white px-2.5 py-1.5 text-xs text-[#17281E] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1C462F]/40"
            >
              <option value="all">All event types</option>
              {distinctTypes.map((t) => (
                <option key={t} value={t}>{formatAlertType(t)}</option>
              ))}
            </select>

            <label className="inline-flex items-center gap-1.5 rounded-lg border border-[#D1C9BA] bg-[#FBF9F5] px-2.5 py-1.5 text-[#4E564F]">
              <input
                type="checkbox"
                checked={activeOnly}
                onChange={(e) => setActiveOnly(e.target.checked)}
                className="rounded border-[#D1C9BA] text-[#1C462F] focus:ring-[#1C462F]"
              />
              Active entries only
            </label>
          </div>
        </div>

        <AlertList alerts={filtered} emptyLabel="No alert events match the current filters." />
      </section>
    </div>
  );
}
