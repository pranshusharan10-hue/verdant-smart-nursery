import { useRef } from "react";
import { AlertTriangle, CloudRain, Droplets, Lock } from "lucide-react";
import { formatAge, formatNumber, ZONE_META, zoneLabel } from "../format";
import type { ZoneSnapshot } from "../types";
import { Pill, StaleBadge } from "./StatusBadges";

interface ZoneSelectorProps {
  zones: ZoneSnapshot[];
  selectedZone: string;
  onSelect: (zone: string) => void;
}

export function ZoneSelector({ zones, selectedZone, onSelect }: ZoneSelectorProps) {
  const buttonRefs = useRef<Array<HTMLButtonElement | null>>([]);

  const handleKeyDown = (idx: number, e: React.KeyboardEvent<HTMLButtonElement>) => {
    if (zones.length === 0) return;
    let next = -1;
    if (e.key === "ArrowRight" || e.key === "ArrowDown") {
      next = (idx + 1) % zones.length;
    } else if (e.key === "ArrowLeft" || e.key === "ArrowUp") {
      next = (idx - 1 + zones.length) % zones.length;
    } else if (e.key === "Home") {
      next = 0;
    } else if (e.key === "End") {
      next = zones.length - 1;
    }
    if (next !== -1) {
      e.preventDefault();
      onSelect(zones[next].zone);
      buttonRefs.current[next]?.focus();
    }
  };

  return (
    <div
      role="tablist"
      aria-label="Plant zones"
      className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4"
    >
      {zones.map((z, idx) => {
        const selected = z.zone === selectedZone;
        const latest = z.latest;
        const locked = Boolean(latest.locked || latest.reason === "timeout_lock");
        const invalidSoil = latest.soil_percent === null || latest.reason === "invalid_soil";
        const low = latest.low_threshold;
        const high = latest.high_threshold;
        const pct = latest.soil_percent ?? 0;

        return (
          <button
            key={z.zone}
            ref={(el) => {
              buttonRefs.current[idx] = el;
            }}
            type="button"
            role="tab"
            aria-selected={selected}
            tabIndex={selected ? 0 : -1}
            onClick={() => onSelect(z.zone)}
            onKeyDown={(e) => handleKeyDown(idx, e)}
            className={[
              "group flex flex-col rounded-xl border bg-white p-4 text-left transition-all focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1C462F]/50",
              selected
                ? "border-[#1C462F] ring-1 ring-[#1C462F]/20 shadow-[0_2px_8px_rgba(20,51,34,0.08)]"
                : "border-[#E4DFD4] shadow-[0_1px_2px_rgba(20,51,34,0.04)] hover:border-[#C8C0AF]",
            ].join(" ")}
          >
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <span className="text-sm font-semibold text-[#143322] truncate">
                    {zoneLabel(z.zone)}
                  </span>
                  {selected && (
                    <span className="h-1.5 w-1.5 rounded-full bg-[#1C462F]" aria-hidden="true" />
                  )}
                </div>
                <div className="text-[11px] italic text-[#6C7066] truncate">
                  {ZONE_META[z.zone]?.species ?? z.device_id}
                </div>
              </div>
              <StaleBadge stale={z.stale} />
            </div>

            <div className="mt-3 flex items-baseline justify-between gap-2">
              <div>
                <div className="text-2xl font-semibold tracking-tight text-[#143322] tabular-nums">
                  {invalidSoil ? "—" : formatNumber(latest.soil_percent, 1, "%")}
                </div>
                <div className="text-[11px] text-[#6C7066]">
                  {invalidSoil ? "Soil sensor fault" : "Soil moisture"}
                </div>
              </div>
              <div className="text-right">
                <div className="text-xs font-medium text-[#17281E] tabular-nums">
                  {formatNumber(latest.temperature_c, 1, "°C")}
                </div>
                <div className="text-[11px] text-[#6C7066] tabular-nums">
                  {formatNumber(latest.humidity_percent, 0, "% RH")}
                </div>
              </div>
            </div>

            <div className="mt-3">
              <div className="relative h-1.5 w-full overflow-hidden rounded-full bg-[#F0EDE5]">
                {low !== undefined && high !== undefined && (
                  <div
                    className="absolute inset-y-0 bg-[#D7E6DC]"
                    style={{ left: `${low}%`, width: `${Math.max(0, high - low)}%` }}
                    aria-hidden="true"
                  />
                )}
                {!invalidSoil && (
                  <div
                    className={`absolute inset-y-0 left-0 rounded-full transition-all ${
                      locked
                        ? "bg-[#991B1B]"
                        : z.stale
                          ? "bg-[#B45309]"
                          : "bg-[#1C462F]"
                    }`}
                    style={{ width: `${Math.max(0, Math.min(100, pct))}%` }}
                  />
                )}
              </div>
              <div className="mt-1.5 flex items-center justify-between text-[11px] text-[#6C7066] tabular-nums">
                <span>
                  Band {low !== undefined ? `${low}–${high}%` : "—"}
                </span>
                <span>{formatAge(z.age_seconds)}</span>
              </div>
            </div>

            <div className="mt-3 flex flex-wrap items-center gap-1.5 pt-2.5 border-t border-[#F0EDE5]">
              {locked ? (
                <Pill tone="danger">
                  <Lock className="h-3 w-3" aria-hidden="true" />
                  Locked
                </Pill>
              ) : invalidSoil ? (
                <Pill tone="warn">
                  <AlertTriangle className="h-3 w-3" aria-hidden="true" />
                  Sensor fault
                </Pill>
              ) : latest.pump_on ? (
                <Pill tone="ok">
                  <Droplets className="h-3 w-3" aria-hidden="true" />
                  Watering
                </Pill>
              ) : (
                <Pill tone="neutral">{latest.mode === "off" ? "Off" : "Idle"}</Pill>
              )}
              {latest.rain && (
                <Pill tone="info">
                  <CloudRain className="h-3 w-3" aria-hidden="true" />
                  Rain
                </Pill>
              )}
              {z.active_alerts.length > 0 && !locked && (
                <Pill tone="warn">{z.active_alerts.length} alert{z.active_alerts.length === 1 ? "" : "s"}</Pill>
              )}
            </div>
          </button>
        );
      })}
    </div>
  );
}
