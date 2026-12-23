import {
  formatAge,
  formatLightReason,
  formatNumber,
  formatPumpReason,
  formatUtcDateTime,
  ZONE_META,
  zoneLabel,
} from "../format";
import type { TelemetryReading, ZoneSnapshot } from "../types";
import { SoilChart } from "../components/SoilChart";
import { GrowLightBadge, LockBadge, Pill, PumpBadge, StaleBadge } from "../components/StatusBadges";
import { ZoneSelector } from "../components/ZoneSelector";

export function ZonesPage({
  zones,
  selectedZone,
  onSelectZone,
  readings,
}: {
  zones: ZoneSnapshot[];
  selectedZone: ZoneSnapshot;
  onSelectZone: (zone: string) => void;
  readings: TelemetryReading[];
}) {
  const latest = selectedZone.latest;
  const recentRows = [...readings].reverse().slice(0, 15);
  const recovery = latest.recovery_summary;

  return (
    <div className="space-y-5">
      <ZoneSelector
        zones={zones}
        selectedZone={selectedZone.zone}
        onSelect={onSelectZone}
      />

      <section className="rounded-xl border border-[#E4DFD4] bg-white p-5 shadow-[0_1px_2px_rgba(20,51,34,0.04)]">
        <div className="flex flex-wrap items-start justify-between gap-3 border-b border-[#F0EDE5] pb-4">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-lg font-semibold text-[#143322]">
                {zoneLabel(selectedZone.zone)} Bay
              </h2>
              <StaleBadge stale={selectedZone.stale} />
              <LockBadge locked={Boolean(latest.locked || latest.reason === "timeout_lock")} />
              <PumpBadge on={latest.pump_on} reason={latest.reason} />
              <GrowLightBadge on={latest.grow_light_on} />
            </div>
            <p className="mt-1 text-xs text-[#6C7066]">
              {ZONE_META[selectedZone.zone]?.species} · {ZONE_META[selectedZone.zone]?.note} · Device ID{" "}
              <span className="font-mono text-[#4E564F]">{selectedZone.device_id}</span>
            </p>
          </div>
          <div className="text-right text-xs text-[#6C7066] tabular-nums">
            <div>Last seen: {formatUtcDateTime(selectedZone.last_seen_at)}</div>
            <div>{formatAge(selectedZone.age_seconds)} · Boot {latest.boot_id.slice(0, 8)}</div>
          </div>
        </div>

        <dl className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
          {[
            ["Soil moisture", latest.soil_percent === null ? "Invalid" : formatNumber(latest.soil_percent, 2, "%")],
            ["Thresholds", latest.low_threshold !== undefined ? `${latest.low_threshold}–${latest.high_threshold}%` : "—"],
            ["Temperature", formatNumber(latest.temperature_c, 2, "°C")],
            ["Humidity", formatNumber(latest.humidity_percent, 2, "%")],
            ["LDR raw", String(latest.ldr_raw)],
            ["MQ-135 raw", String(latest.mq135_raw)],
            ["MQ-135 baseline", formatNumber(latest.mq135_baseline, 1)],
            ["Motion (PIR)", latest.pir_state ? "Detected" : "Clear"],
            ["Mode", latest.mode ? latest.mode.toUpperCase() : "AUTO"],
            ["Pump reason", formatPumpReason(latest.reason)],
            ["Grow light", formatLightReason(latest.grow_light_reason)],
            ["Active faults", (latest.faults?.length ?? 0) > 0 ? latest.faults!.join(", ") : "None"],
          ].map(([label, value]) => (
            <div key={label} className="rounded-lg bg-[#F6F4EE] px-3 py-2.5">
              <dt className="text-[11px] text-[#6C7066]">{label}</dt>
              <dd className="mt-0.5 text-sm font-semibold text-[#143322] tabular-nums truncate" title={value}>
                {value}
              </dd>
            </div>
          ))}
        </dl>

        {recovery && (
          <div className="mt-4 rounded-lg border border-[#CBD5E1] bg-[#F1F5F9] px-4 py-3 text-xs text-[#334155]">
            <div className="font-semibold text-[#17281E]">Last blackout recovery summary</div>
            <div className="mt-1 flex flex-wrap gap-4 tabular-nums">
              <span>Suppressed ticks: {String(recovery.suppressed_ticks ?? "—")}</span>
              <span>Suppressed commands: {String(recovery.suppressed_commands ?? "—")}</span>
              <span>Locked: {String(Boolean(recovery.locked))}</span>
              <span>Decisions: {recovery.decisions?.join(" → ") || "—"}</span>
            </div>
          </div>
        )}
      </section>

      <section className="rounded-xl border border-[#E4DFD4] bg-white p-5 shadow-[0_1px_2px_rgba(20,51,34,0.04)]">
        <div className="mb-3">
          <h3 className="text-sm font-semibold text-[#143322]">Soil moisture trend</h3>
          <p className="text-xs text-[#6C7066]">Gaps indicate invalid/missing soil sensor readings (no interpolation).</p>
        </div>
        <SoilChart
          readings={readings}
          lowThreshold={latest.low_threshold}
          highThreshold={latest.high_threshold}
          stale={selectedZone.stale}
          height={250}
        />
      </section>

      <section className="rounded-xl border border-[#E4DFD4] bg-white p-5 shadow-[0_1px_2px_rgba(20,51,34,0.04)]">
        <div className="mb-3 flex items-center justify-between">
          <h3 className="text-sm font-semibold text-[#143322]">Recent committed telemetry</h3>
          <Pill tone="neutral">Latest {recentRows.length} rows</Pill>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[680px] border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-[#E4DFD4] text-[11px] font-semibold uppercase tracking-wide text-[#6C7066]">
                <th className="py-2 pr-3">Seq</th>
                <th className="py-2 pr-3">Recorded (UTC)</th>
                <th className="py-2 pr-3">Soil</th>
                <th className="py-2 pr-3">Temp</th>
                <th className="py-2 pr-3">Humidity</th>
                <th className="py-2 pr-3">LDR</th>
                <th className="py-2 pr-3">MQ-135</th>
                <th className="py-2 pr-3">Pump</th>
                <th className="py-2">Reason</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#F0EDE5] tabular-nums">
              {recentRows.map((r) => (
                <tr key={r.id} className="hover:bg-[#FBF9F5]">
                  <td className="py-2 pr-3 font-medium text-[#143322]">#{r.seq}</td>
                  <td className="py-2 pr-3 text-[#6C7066] whitespace-nowrap">{formatUtcDateTime(r.timestamp)}</td>
                  <td className="py-2 pr-3">{r.soil_percent === null ? "Invalid" : `${r.soil_percent.toFixed(1)}%`}</td>
                  <td className="py-2 pr-3">{r.temperature_c.toFixed(1)}°C</td>
                  <td className="py-2 pr-3">{r.humidity_percent.toFixed(1)}%</td>
                  <td className="py-2 pr-3">{r.ldr_raw}</td>
                  <td className="py-2 pr-3">{r.mq135_raw}</td>
                  <td className="py-2 pr-3">{r.pump_on ? "ON" : "OFF"}</td>
                  <td className="py-2 text-[#4E564F]">{r.reason}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
