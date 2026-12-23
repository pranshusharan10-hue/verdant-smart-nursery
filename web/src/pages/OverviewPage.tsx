import {
  Activity,
  AlertTriangle,
  Droplets,
  Sun,
  Thermometer,
  Wind,
} from "lucide-react";
import {
  formatAge,
  formatLightReason,
  formatNumber,
  formatPumpReason,
  formatUtcTime,
  zoneLabel,
} from "../format";
import type {
  AlertEvent,
  CommandRecord,
  CommandRequestBody,
  NavPage,
  TelemetryReading,
  ZoneSnapshot,
} from "../types";
import { AlertList } from "../components/AlertList";
import { FaultPanel } from "../components/FaultPanel";
import { SoilChart } from "../components/SoilChart";
import { GrowLightBadge, LockBadge, Pill, PumpBadge, StaleBadge } from "../components/StatusBadges";
import { ZoneControls } from "../components/ZoneControls";
import { ZoneSelector } from "../components/ZoneSelector";

interface OverviewPageProps {
  zones: ZoneSnapshot[];
  selectedZone: ZoneSnapshot;
  onSelectZone: (zone: string) => void;
  readings: TelemetryReading[];
  alerts: AlertEvent[];
  inFlightActions: Record<string, boolean>;
  onSendCommand: (
    zone: string,
    body: CommandRequestBody,
    keySuffix?: string,
  ) => Promise<CommandRecord | null>;
  onNavigate: (page: NavPage) => void;
}

export function OverviewPage({
  zones,
  selectedZone,
  onSelectZone,
  readings,
  alerts,
  inFlightActions,
  onSendCommand,
  onNavigate,
}: OverviewPageProps) {
  const latest = selectedZone.latest;
  const activePumps = zones.filter((z) => z.latest.pump_on).length;
  const staleZones = zones.filter((z) => z.stale).length;
  const lockedZones = zones.filter((z) => z.latest.locked || z.latest.reason === "timeout_lock").length;
  const lightZones = zones.filter((z) => z.latest.grow_light_on).length;

  return (
    <div className="space-y-5">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <div className="rounded-xl border border-[#E4DFD4] bg-white px-4 py-3.5 shadow-[0_1px_2px_rgba(20,51,34,0.04)]">
          <div className="text-xs font-medium text-[#6C7066]">Active zones</div>
          <div className="mt-1 flex items-baseline gap-2">
            <span className="text-2xl font-semibold text-[#143322] tabular-nums">
              {zones.length - staleZones}/{zones.length}
            </span>
            <span className="text-xs text-[#6C7066]">
              {staleZones > 0 ? `${staleZones} stale` : "All fresh"}
            </span>
          </div>
        </div>
        <div className="rounded-xl border border-[#E4DFD4] bg-white px-4 py-3.5 shadow-[0_1px_2px_rgba(20,51,34,0.04)]">
          <div className="text-xs font-medium text-[#6C7066]">Pumps running</div>
          <div className="mt-1 flex items-baseline gap-2">
            <span className="text-2xl font-semibold text-[#143322] tabular-nums">
              {activePumps}
            </span>
            <span className="text-xs text-[#6C7066]">
              {lockedZones > 0 ? `${lockedZones} locked` : "No lockouts"}
            </span>
          </div>
        </div>
        <div className="rounded-xl border border-[#E4DFD4] bg-white px-4 py-3.5 shadow-[0_1px_2px_rgba(20,51,34,0.04)]">
          <div className="text-xs font-medium text-[#6C7066]">Grow lights on</div>
          <div className="mt-1 flex items-baseline gap-2">
            <span className="text-2xl font-semibold text-[#143322] tabular-nums">
              {lightZones}
            </span>
            <span className="text-xs text-[#6C7066]">Daytime schedule</span>
          </div>
        </div>
        <div className="rounded-xl border border-[#E4DFD4] bg-white px-4 py-3.5 shadow-[0_1px_2px_rgba(20,51,34,0.04)]">
          <div className="text-xs font-medium text-[#6C7066]">Selected seq</div>
          <div className="mt-1 flex items-baseline gap-2">
            <span className="text-2xl font-semibold text-[#143322] tabular-nums">
              #{latest.seq}
            </span>
            <span className="text-xs text-[#6C7066] tabular-nums">
              {formatAge(selectedZone.age_seconds)}
            </span>
          </div>
        </div>
      </div>

      <section aria-label="Zone selector">
        <ZoneSelector
          zones={zones}
          selectedZone={selectedZone.zone}
          onSelect={onSelectZone}
        />
      </section>

      <div className="grid grid-cols-1 gap-5 xl:grid-cols-12">
        <div className="space-y-5 xl:col-span-8">
          <section className="rounded-xl border border-[#E4DFD4] bg-white p-5 shadow-[0_1px_2px_rgba(20,51,34,0.04)]">
            <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <h2 className="text-base font-semibold text-[#143322]">
                    {zoneLabel(selectedZone.zone)} soil moisture
                  </h2>
                  <StaleBadge stale={selectedZone.stale} />
                  <LockBadge locked={Boolean(latest.locked || latest.reason === "timeout_lock")} />
                </div>
                <p className="mt-0.5 text-xs text-[#6C7066] tabular-nums">
                  {selectedZone.stale
                    ? `Preserving last-known reading from ${formatUtcTime(selectedZone.last_seen_at)}.`
                    : `Last seen ${formatUtcTime(selectedZone.last_seen_at)} · Showing ${readings.length} committed points (bounded)`}
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-1.5">
                <PumpBadge on={latest.pump_on} reason={latest.reason} />
                <GrowLightBadge on={latest.grow_light_on} />
              </div>
            </div>

            <SoilChart
              readings={readings}
              lowThreshold={latest.low_threshold}
              highThreshold={latest.high_threshold}
              stale={selectedZone.stale}
              height={290}
            />

            <div className="mt-4 grid grid-cols-2 gap-3 border-t border-[#F0EDE5] pt-4 sm:grid-cols-4">
              <div className="rounded-lg bg-[#F6F4EE] px-3 py-2.5">
                <div className="flex items-center gap-1.5 text-[11px] font-medium text-[#6C7066]">
                  <Thermometer className="h-3.5 w-3.5" aria-hidden="true" />
                  Temperature
                </div>
                <div className="mt-1 text-base font-semibold text-[#143322] tabular-nums">
                  {formatNumber(latest.temperature_c, 1, "°C")}
                </div>
                {latest.high_temp_warning && (
                  <div className="mt-0.5 text-[10px] font-semibold text-[#92400E]">High temp warning</div>
                )}
              </div>

              <div className="rounded-lg bg-[#F6F4EE] px-3 py-2.5">
                <div className="flex items-center gap-1.5 text-[11px] font-medium text-[#6C7066]">
                  <Droplets className="h-3.5 w-3.5" aria-hidden="true" />
                  Humidity
                </div>
                <div className="mt-1 text-base font-semibold text-[#143322] tabular-nums">
                  {formatNumber(latest.humidity_percent, 1, "%")}
                </div>
                <div className="mt-0.5 text-[10px] text-[#6C7066]">Relative humidity</div>
              </div>

              <div className="rounded-lg bg-[#F6F4EE] px-3 py-2.5">
                <div className="flex items-center gap-1.5 text-[11px] font-medium text-[#6C7066]">
                  <Sun className="h-3.5 w-3.5" aria-hidden="true" />
                  Light / Grow lamp
                </div>
                <div className="mt-1 text-base font-semibold text-[#143322] tabular-nums">
                  {latest.ldr_raw} <span className="text-[11px] font-normal text-[#6C7066]">LDR</span>
                </div>
                <div className="mt-0.5 text-[10px] text-[#6C7066] truncate">
                  {formatLightReason(latest.grow_light_reason)}
                </div>
              </div>

              <div className="rounded-lg bg-[#F6F4EE] px-3 py-2.5">
                <div className="flex items-center gap-1.5 text-[11px] font-medium text-[#6C7066]">
                  <Wind className="h-3.5 w-3.5" aria-hidden="true" />
                  MQ-135 / Motion
                </div>
                <div className="mt-1 text-base font-semibold text-[#143322] tabular-nums">
                  {latest.mq135_raw} <span className="text-[11px] font-normal text-[#6C7066]">raw</span>
                </div>
                <div className="mt-0.5 flex items-center gap-1 text-[10px] text-[#6C7066]">
                  <Activity className="h-3 w-3" aria-hidden="true" />
                  {latest.pir_state ? "Motion active" : "No motion"}
                </div>
              </div>
            </div>

            <div className="mt-3 flex flex-wrap items-center gap-2 text-xs text-[#4E564F]">
              <span className="font-medium text-[#143322]">Pump reason:</span>
              <span>{formatPumpReason(latest.reason)}</span>
              {latest.mq135_trend_warning && <Pill tone="warn">MQ-135 trend warning</Pill>}
              {latest.soil_stuck && (
                <Pill tone="warn">
                  <AlertTriangle className="h-3 w-3" aria-hidden="true" />
                  Soil stuck
                </Pill>
              )}
              {latest.manual_remaining_seconds !== undefined && latest.manual_remaining_seconds > 0 && (
                <Pill tone="info" className="tabular-nums">
                  Manual {latest.manual_remaining_seconds.toFixed(1)}s left
                </Pill>
              )}
            </div>
          </section>

          <section className="rounded-xl border border-[#E4DFD4] bg-white p-5 shadow-[0_1px_2px_rgba(20,51,34,0.04)]">
            <div className="mb-3 flex items-center justify-between gap-2">
              <div>
                <h2 className="text-sm font-semibold text-[#143322]">Recent event timeline</h2>
                <p className="text-xs text-[#6C7066]">Persisted alert transitions, motion, and blackout recoveries</p>
              </div>
              <button
                type="button"
                onClick={() => onNavigate("alerts")}
                className="shrink-0 whitespace-nowrap text-xs font-medium text-[#1C462F] hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1C462F]/40 rounded"
              >
                View all alerts
              </button>
            </div>
            <AlertList alerts={alerts.slice(0, 6)} compact />
          </section>
        </div>

        <div className="space-y-5 xl:col-span-4">
          <section className="rounded-xl border border-[#E4DFD4] bg-white p-5 shadow-[0_1px_2px_rgba(20,51,34,0.04)]">
            <h2 className="mb-3 text-sm font-semibold text-[#143322]">Zone controls</h2>
            <ZoneControls
              zone={selectedZone}
              inFlightActions={inFlightActions}
              onSendCommand={onSendCommand}
              compact
            />
          </section>

          <section className="rounded-xl border border-[#E4DFD4] bg-white p-5 shadow-[0_1px_2px_rgba(20,51,34,0.04)]">
            <div className="mb-3 flex items-center justify-between gap-2">
              <h2 className="text-sm font-semibold text-[#143322]">Fault simulation</h2>
              <button
                type="button"
                onClick={() => onNavigate("lab")}
                className="text-xs font-medium text-[#1C462F] hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1C462F]/40 rounded"
              >
                Open lab
              </button>
            </div>
            <FaultPanel
              zone={selectedZone}
              inFlightActions={inFlightActions}
              onSendCommand={onSendCommand}
              compact
            />
          </section>
        </div>
      </div>
    </div>
  );
}
