import { FlaskConical } from "lucide-react";
import { zoneLabel } from "../format";
import type { AlertEvent, CommandRecord, CommandRequestBody, DemoStatus, ZoneSnapshot } from "../types";
import { AlertList } from "../components/AlertList";
import { CommandLog } from "../components/CommandLog";
import { DemoPanel } from "../components/DemoPanel";
import { FaultPanel } from "../components/FaultPanel";
import { LockBadge, PumpBadge, StaleBadge } from "../components/StatusBadges";
import { ZoneControls } from "../components/ZoneControls";
import { ZoneSelector } from "../components/ZoneSelector";

export function SimulationLabPage({
  zones,
  selectedZone,
  onSelectZone,
  alerts,
  commands,
  demoStatus,
  mqttConnected,
  inFlightActions,
  onSendCommand,
  onStartDemo,
  onRestoreDemo,
}: {
  zones: ZoneSnapshot[];
  selectedZone: ZoneSnapshot;
  onSelectZone: (zone: string) => void;
  alerts: AlertEvent[];
  commands: CommandRecord[];
  demoStatus: DemoStatus | null;
  mqttConnected: boolean | null;
  inFlightActions: Record<string, boolean>;
  onSendCommand: (
    zone: string,
    body: CommandRequestBody,
    keySuffix?: string,
  ) => Promise<CommandRecord | null>;
  onStartDemo: () => Promise<DemoStatus | null>;
  onRestoreDemo: () => Promise<DemoStatus | null>;
}) {
  const zoneAlerts = alerts.filter((a) => a.zone === selectedZone.zone).slice(0, 8);
  const zoneCommands = commands.filter((c) => c.zone === selectedZone.zone).slice(0, 12);

  return (
    <div className="space-y-5">
      <div className="flex items-start gap-3 rounded-xl border border-[#D1C9BA] bg-[#EFEBE1] px-4 py-3 text-xs text-[#4E4638]">
        <FlaskConical className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
        <div>
          <span className="font-semibold text-[#17281E]">Software simulation sandbox.</span>{" "}
          Inject faults or timed telemetry blackouts per zone to observe local safety interlocks,
          timeout lockouts, stale detection (&gt;6s), and recovery summaries. Other zones remain live.
        </div>
      </div>

      <DemoPanel
        demo={demoStatus}
        mqttConnected={mqttConnected}
        onStart={onStartDemo}
        onRestore={onRestoreDemo}
      />

      <ZoneSelector
        zones={zones}
        selectedZone={selectedZone.zone}
        onSelect={onSelectZone}
      />

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        <section className="rounded-xl border border-[#E4DFD4] bg-white p-5 shadow-[0_1px_2px_rgba(20,51,34,0.04)] lg:col-span-6">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-sm font-semibold text-[#143322]">
              Faults & blackout ({zoneLabel(selectedZone.zone)})
            </h2>
            <div className="flex flex-wrap gap-1.5">
              <StaleBadge stale={selectedZone.stale} />
              <LockBadge locked={Boolean(selectedZone.latest.locked || selectedZone.latest.reason === "timeout_lock")} />
              <PumpBadge on={selectedZone.latest.pump_on} reason={selectedZone.latest.reason} />
            </div>
          </div>
          <FaultPanel
            zone={selectedZone}
            inFlightActions={inFlightActions}
            onSendCommand={onSendCommand}
          />
        </section>

        <section className="rounded-xl border border-[#E4DFD4] bg-white p-5 shadow-[0_1px_2px_rgba(20,51,34,0.04)] lg:col-span-6">
          <h2 className="mb-3 text-sm font-semibold text-[#143322]">
            Recovery & actuator controls ({zoneLabel(selectedZone.zone)})
          </h2>
          <ZoneControls
            allowCommandId
            zone={selectedZone}
            inFlightActions={inFlightActions}
            onSendCommand={onSendCommand}
          />
        </section>
      </div>

      <div className="grid grid-cols-1 gap-5 xl:grid-cols-2">
        <section className="rounded-xl border border-[#E4DFD4] bg-white p-5 shadow-[0_1px_2px_rgba(20,51,34,0.04)]">
          <h2 className="mb-3 text-sm font-semibold text-[#143322]">
            Recent events ({zoneLabel(selectedZone.zone)})
          </h2>
          <AlertList alerts={zoneAlerts} compact emptyLabel="No events for this zone yet." />
        </section>

        <section className="rounded-xl border border-[#E4DFD4] bg-white p-5 shadow-[0_1px_2px_rgba(20,51,34,0.04)]">
          <h2 className="mb-3 text-sm font-semibold text-[#143322]">
            Recent commands ({zoneLabel(selectedZone.zone)})
          </h2>
          <CommandLog commands={zoneCommands} />
        </section>
      </div>
    </div>
  );
}
