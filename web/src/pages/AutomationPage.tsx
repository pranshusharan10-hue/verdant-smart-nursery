import { formatLightReason, formatPumpReason, zoneLabel } from "../format";
import type { CommandRecord, CommandRequestBody, ZoneSnapshot } from "../types";
import { CommandLog } from "../components/CommandLog";
import { GrowLightBadge, LockBadge, PumpBadge, StaleBadge } from "../components/StatusBadges";
import { ZoneControls } from "../components/ZoneControls";
import { ZoneSelector } from "../components/ZoneSelector";

export function AutomationPage({
  zones,
  selectedZone,
  onSelectZone,
  commands,
  inFlightActions,
  onSendCommand,
}: {
  zones: ZoneSnapshot[];
  selectedZone: ZoneSnapshot;
  onSelectZone: (zone: string) => void;
  commands: CommandRecord[];
  inFlightActions: Record<string, boolean>;
  onSendCommand: (
    zone: string,
    body: CommandRequestBody,
    keySuffix?: string,
  ) => Promise<CommandRecord | null>;
}) {
  const latest = selectedZone.latest;
  const zoneCommands = commands.filter((c) => c.zone === selectedZone.zone);

  return (
    <div className="space-y-5">
      <ZoneSelector
        zones={zones}
        selectedZone={selectedZone.zone}
        onSelect={onSelectZone}
      />

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        <section className="rounded-xl border border-[#E4DFD4] bg-white p-5 shadow-[0_1px_2px_rgba(20,51,34,0.04)] lg:col-span-5">
          <h2 className="mb-3 text-sm font-semibold text-[#143322]">
            Control {zoneLabel(selectedZone.zone)}
          </h2>
          <ZoneControls
            zone={selectedZone}
            inFlightActions={inFlightActions}
            onSendCommand={onSendCommand}
          />
        </section>

        <div className="space-y-5 lg:col-span-7">
          <section className="rounded-xl border border-[#E4DFD4] bg-white p-5 shadow-[0_1px_2px_rgba(20,51,34,0.04)]">
            <h2 className="mb-3 text-sm font-semibold text-[#143322]">Interlocks & lighting schedule</h2>
            <div className="mb-3 flex flex-wrap gap-2">
              <StaleBadge stale={selectedZone.stale} />
              <LockBadge locked={Boolean(latest.locked || latest.reason === "timeout_lock")} />
              <PumpBadge on={latest.pump_on} reason={latest.reason} />
              <GrowLightBadge on={latest.grow_light_on} />
            </div>
            <dl className="grid grid-cols-1 gap-3 sm:grid-cols-2 text-xs">
              <div className="rounded-lg bg-[#F6F4EE] p-3">
                <dt className="text-[#6C7066]">Watering decision</dt>
                <dd className="mt-0.5">
                  <div className="font-semibold text-[#143322]">{formatPumpReason(latest.reason)}</div>
                  <p className="mt-1 text-[11px] text-[#6C7066]">
                    Auto hysteresis turns pump ON ≤ low threshold and OFF ≥ high threshold.
                  </p>
                </dd>
              </div>
              <div className="rounded-lg bg-[#F6F4EE] p-3">
                <dt className="text-[#6C7066]">Timeout safety latch</dt>
                <dd className="mt-0.5">
                  <div className="font-semibold text-[#143322]">
                    {latest.locked ? "Engaged (explicit reset required)" : "Armed (8 ticks / 16s cap)"}
                  </div>
                  <p className="mt-1 text-[11px] text-[#6C7066]">
                    Simulated rule only; never a real hardware safety guarantee.
                  </p>
                </dd>
              </div>
              <div className="rounded-lg bg-[#F6F4EE] p-3">
                <dt className="text-[#6C7066]">Grow-light controller</dt>
                <dd className="mt-0.5">
                  <div className="font-semibold text-[#143322]">
                    {formatLightReason(latest.grow_light_reason)}
                  </div>
                  <p className="mt-1 text-[11px] text-[#6C7066]">
                    Daytime schedule 06:00–20:00 simulated; turns ON when LDR &lt; 1800.
                  </p>
                </dd>
              </div>
              <div className="rounded-lg bg-[#F6F4EE] p-3">
                <dt className="text-[#6C7066]">Manual override timer</dt>
                <dd className="mt-0.5">
                  <div className="font-semibold text-[#143322] tabular-nums">
                    {latest.manual_remaining_seconds && latest.manual_remaining_seconds > 0
                      ? `${latest.manual_remaining_seconds.toFixed(1)}s remaining`
                      : "Inactive"}
                  </div>
                  <p className="mt-1 text-[11px] text-[#6C7066]">
                    Bounded 1–16s per command; cannot extend the 16s monotonic cap.
                  </p>
                </dd>
              </div>
            </dl>
          </section>

          <section className="rounded-xl border border-[#E4DFD4] bg-white p-5 shadow-[0_1px_2px_rgba(20,51,34,0.04)]">
            <h2 className="mb-3 text-sm font-semibold text-[#143322]">
              Command audit ({zoneLabel(selectedZone.zone)})
            </h2>
            <CommandLog
              commands={zoneCommands}
              emptyLabel={`No commands recorded for ${zoneLabel(selectedZone.zone)}.`}
            />
          </section>
        </div>
      </div>
    </div>
  );
}
