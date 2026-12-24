import { useState } from "react";
import { AlertTriangle, CloudRain, Radio, ShieldCheck, Unplug } from "lucide-react";
import { zoneLabel } from "../format";
import type { CommandRecord, CommandRequestBody, FaultKind, ZoneSnapshot } from "../types";

const FAULT_OPTIONS: Array<{ id: FaultKind; label: string; desc: string }> = [
  { id: "no_flow", label: "No flow", desc: "Pump draws power but delivers no water; triggers lockout." },
  { id: "invalid_soil", label: "Invalid soil", desc: "Publishes null soil reading; pump halts immediately." },
  { id: "stuck_soil", label: "Stuck soil", desc: "Freezes reported soil value while true state drifts." },
  { id: "motion", label: "PIR motion", desc: "Hold motion high. An event fires on the rising edge." },
  { id: "high_temp", label: "Heat spike", desc: "Report 38°C while enabled. Weather simulation continues." },
  { id: "mq135_trend", label: "Air sensor spike", desc: "Hold raw MQ-135 at 650 after warm-up. The trend rule still applies." },
];

interface FaultPanelProps {
  zone: ZoneSnapshot;
  inFlightActions: Record<string, boolean>;
  onSendCommand: (
    zone: string,
    body: CommandRequestBody,
    keySuffix?: string,
  ) => Promise<CommandRecord | null>;
  compact?: boolean;
}

export function FaultPanel({
  zone,
  inFlightActions,
  onSendCommand,
  compact = false,
}: FaultPanelProps) {
  const activeFaults = new Set(zone.latest.faults ?? []);
  const rainOn = Boolean(zone.latest.rain);
  const [blackoutDuration, setBlackoutDuration] = useState("15");
  const [blackoutError, setBlackoutError] = useState<string | null>(null);

  const busy = (key: string) => Boolean(inFlightActions[`${zone.zone}:${key}`]);

  const handleBlackout = () => {
    const secs = Number(blackoutDuration);
    if (!Number.isInteger(secs) || secs < 1 || secs > 60) {
      setBlackoutError("Enter a whole number between 1 and 60 seconds.");
      return;
    }
    setBlackoutError(null);
    void onSendCommand(zone.zone, {
      action: "blackout",
      params: { duration_seconds: secs },
    });
  };

  return (
    <div className="space-y-3.5">
      <div className="flex items-center justify-between gap-2 rounded-lg border border-[#E4DFD4] bg-[#FBF9F5] px-3 py-2.5">
        <div className="flex items-center gap-2.5 min-w-0">
          <CloudRain className="h-4 w-4 shrink-0 text-[#4E564F]" aria-hidden="true" />
          <div className="min-w-0">
            <div className="text-xs font-semibold text-[#143322]">Simulated rain</div>
            {!compact && (
              <div className="text-[11px] text-[#6C7066]">Cools air, dims LDR, increases moisture</div>
            )}
          </div>
        </div>
        <button
          type="button"
          disabled={busy("set_rain")}
          onClick={() =>
            void onSendCommand(zone.zone, {
              action: "set_rain",
              params: { enabled: !rainOn },
            })
          }
          className={[
            "rounded-md border px-2.5 py-1 text-xs font-medium transition-colors disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1C462F]/40",
            rainOn
              ? "border-[#1C462F] bg-[#E5EFE9] text-[#143322]"
              : "border-[#D1C9BA] bg-white text-[#4E564F] hover:bg-[#F0EDE5]",
          ].join(" ")}
        >
          {busy("set_rain") ? "Pending…" : rainOn ? "Turn off" : "Enable"}
        </button>
      </div>

      <div className="space-y-2">
        <div className="flex items-center justify-between">
          <span className="text-xs font-medium text-[#143322]">
            Fault injection ({zoneLabel(zone.zone)})
          </span>
          {activeFaults.size > 0 && (
            <button
              type="button"
              disabled={busy("clear_faults")}
              onClick={() =>
                void onSendCommand(
                  zone.zone,
                  { action: "set_fault", params: { fault: "none" } },
                  "clear_faults",
                )
              }
              className="inline-flex items-center gap-1 text-[11px] font-medium text-[#1C462F] hover:underline disabled:opacity-50"
            >
              <ShieldCheck className="h-3 w-3" aria-hidden="true" />
              Clear all
            </button>
          )}
        </div>

        <div className={compact ? "grid grid-cols-1 gap-1.5" : "space-y-2"}>
          {FAULT_OPTIONS.filter((_, i) => !compact || i < 3).map((f) => {
            const on = activeFaults.has(f.id);
            const key = `fault:${f.id}`;
            return (
              <div
                key={f.id}
                className={[
                  "flex items-center justify-between gap-2 rounded-lg border px-3 py-2",
                  on ? "border-[#F5D08A] bg-[#FEF9EC]" : "border-[#E4DFD4] bg-white",
                ].join(" ")}
              >
                <div className="min-w-0">
                  <div className="flex items-center gap-1.5 text-xs font-medium text-[#143322]">
                    {on ? (
                      <AlertTriangle className="h-3.5 w-3.5 text-[#92400E]" aria-hidden="true" />
                    ) : (
                      <Unplug className="h-3.5 w-3.5 text-[#6C7066]" aria-hidden="true" />
                    )}
                    <span>{f.label}</span>
                  </div>
                  {!compact && <p className="mt-0.5 text-[11px] text-[#6C7066]">{f.desc}</p>}
                </div>
                <button
                  type="button"
                  disabled={busy(key)}
                  onClick={() =>
                    void onSendCommand(
                      zone.zone,
                      { action: "set_fault", params: { fault: f.id, enabled: !on } },
                      key,
                    )
                  }
                  className={[
                    "shrink-0 rounded-md border px-2.5 py-1 text-xs font-medium transition-colors disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1C462F]/40",
                    on
                      ? "border-[#B45309] bg-[#FEF3C7] text-[#92400E] hover:bg-[#FDE68A]"
                      : "border-[#D1C9BA] bg-white text-[#4E564F] hover:bg-[#F0EDE5]",
                  ].join(" ")}
                >
                  {busy(key) ? "…" : on ? "Disable" : "Inject"}
                </button>
              </div>
            );
          })}
        </div>
      </div>

      <div className="border-t border-[#F0EDE5] pt-3">
        <label htmlFor={`blackout-${zone.zone}-${compact ? "c" : "f"}`} className="block text-xs font-medium text-[#143322]">
          Telemetry blackout (1–60s)
        </label>
        <div className="mt-1.5 flex gap-2">
          <input
            id={`blackout-${zone.zone}-${compact ? "c" : "f"}`}
            type="number"
            min={1}
            max={60}
            step={1}
            value={blackoutDuration}
            onChange={(e) => setBlackoutDuration(e.target.value)}
            className="w-20 rounded-lg border border-[#D1C9BA] bg-white px-2.5 py-1.5 text-sm text-[#17281E] tabular-nums focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1C462F]/40"
          />
          <button
            type="button"
            disabled={busy("blackout")}
            onClick={handleBlackout}
            className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg border border-[#D1C9BA] bg-[#FBF9F5] px-3 py-1.5 text-xs font-semibold text-[#17281E] hover:bg-[#F0EDE5] disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1C462F]/40"
          >
            <Radio className="h-3.5 w-3.5 text-[#92400E]" aria-hidden="true" />
            {busy("blackout") ? "Pending…" : "Start blackout"}
          </button>
        </div>
        {blackoutError && (
          <p className="mt-1 text-[11px] text-[#991B1B]" role="alert">{blackoutError}</p>
        )}
        <p className="mt-1 text-[11px] text-[#6C7066]">
          Suppresses telemetry & commands for {zoneLabel(zone.zone)} only; local safety continues.
        </p>
      </div>
    </div>
  );
}
