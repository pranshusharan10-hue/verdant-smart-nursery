import { getAlerts } from "../api";
import { useEffect, useMemo, useState } from "react";
import { ZONE_ORDER, formatAlertType, zoneLabel } from "../format";
import type { AlertsResponse, AlertEvent, ZoneSnapshot } from "../types";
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

  const distinctTypes = useMemo(() => Array.from(new Set([
    "timeout_lock", "invalid_soil", "stuck_soil", "high_temp", "mq135_trend",
    "stale", "motion", "recovery_summary", ...alerts.map(a => a.alert_type),
  ])).sort(), [alerts]);
  const [query, setQuery] = useState("");
  const [search, setSearch] = useState("");
  const [cursors, setCursors] = useState<number[]>([]);
  const [page, setPage] = useState<AlertsResponse | null>(null);
  const [error, setError] = useState(false);
  const [retry, setRetry] = useState(0);
  const beforeId = cursors.at(-1);
  const revision = !beforeId || activeOnly ? alerts[0]?.id : undefined;

  useEffect(() => {
    const controller = new AbortController();
    setError(false);
    void getAlerts({
      zone: zoneFilter === "all" ? undefined : zoneFilter,
      alertType: typeFilter === "all" ? undefined : typeFilter,
      search, activeOnly, beforeId, limit: 25,
    }, controller.signal).then(res => {
      if (!controller.signal.aborted) setPage(res);
    }).catch(() => {
      if (!controller.signal.aborted) setError(true);
    });
    return () => controller.abort();
  }, [zoneFilter, typeFilter, activeOnly, search, beforeId, revision, retry]);

  function resetPages() {
    setCursors([]);
    setPage(null);
    setRetry(n => n + 1);
  }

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
              {page ? `Showing ${page.count} events · Page ${cursors.length + 1}` : "Loading history…"}
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2 text-xs">
            <label className="sr-only" htmlFor="alert-zone-filter">Filter by zone</label>
            <select
              id="alert-zone-filter"
              value={zoneFilter}
              onChange={(e) => { resetPages(); setZoneFilter(e.target.value); }}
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
              onChange={(e) => { resetPages(); setTypeFilter(e.target.value); }}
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
                onChange={(e) => { resetPages(); setActiveOnly(e.target.checked); }}
                className="rounded border-[#D1C9BA] text-[#1C462F] focus:ring-[#1C462F]"
              />
              Active entries only
            </label>
          </div>
        </div>

        <form className="mb-4 flex flex-wrap items-center gap-2 text-xs"
          onSubmit={e => { e.preventDefault(); resetPages(); setSearch(query.trim()); }}>
          <input type="search" aria-label="Search alert messages" placeholder="Search alert messages"
            className="min-w-0 flex-auto rounded-lg border border-[#D1C9BA] p-2"
            maxLength={100} value={query} onChange={e => setQuery(e.target.value)} />
          <button className="rounded-lg bg-[#1C462F] px-3 py-2 text-white">Search</button>
          <button type="button" className="rounded-lg border border-[#D1C9BA] px-3 py-2"
            onClick={() => { resetPages(); setQuery(""); setSearch(""); setZoneFilter("all");
              setTypeFilter("all"); setActiveOnly(false); }}>Clear filters</button>
        </form>
        {search && <p className="break-words text-xs">Messages containing “{search}”</p>}
        {error ? <p role="alert" className="text-sm text-red-800">Unable to load alert history.{" "}
          <button className="underline" onClick={() => setRetry(n => n + 1)}>Retry history</button></p>
          : page && <AlertList alerts={page.items} emptyLabel="No alert events match the current filters." />}
        <div className="mt-4 flex justify-between text-xs">
          <button disabled={!beforeId} className="rounded-lg border px-3 py-2 disabled:opacity-50"
            onClick={() => { setPage(null); setCursors(prev => prev.slice(0, -1)); }}>Newer events</button>
          <button disabled={!page?.next_before_id || error} className="rounded-lg border px-3 py-2 disabled:opacity-50"
            onClick={() => {
              const cursor = page?.next_before_id;
              if (cursor) { setPage(null); setCursors(prev => [...prev, cursor]); }
            }}>Older events</button>
        </div>
      </section>
    </div>
  );
}
