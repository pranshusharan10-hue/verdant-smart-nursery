import { useEffect, useState } from "react";
import { Droplets, Play, Power, RotateCcw, Save } from "lucide-react";
import type { CommandRecord, CommandRequestBody, ZoneSnapshot } from "../types";
import { zoneLabel } from "../format";

interface ZoneControlsProps {
  zone: ZoneSnapshot;
  inFlightActions: Record<string, boolean>;
  onSendCommand: (
    zone: string,
    body: CommandRequestBody,
    keySuffix?: string,
  ) => Promise<CommandRecord | null>;
  compact?: boolean;
  allowCommandId?: boolean;
}

export function ZoneControls({
  zone,
  inFlightActions,
  onSendCommand: dispatch,
  compact = false,
  allowCommandId = false,
}: ZoneControlsProps) {
  const latest = zone.latest;
  const locked = Boolean(latest.locked || latest.reason === "timeout_lock");
  const mode = latest.mode ?? "auto";

  const [expiry, setExpiry] = useState("");
  const [commandId, setCommandId] = useState("");
  const onSendCommand: ZoneControlsProps["onSendCommand"] = (id, body, key) =>
    dispatch(id, { ...body, ...(expiry && { ttl_seconds: Number(expiry) }),
      ...(allowCommandId && commandId.trim() && { command_id: commandId.trim() }) }, key);
  const [duration, setDuration] = useState("8");
  const [lowInput, setLowInput] = useState(
    latest.low_threshold !== undefined ? String(latest.low_threshold) : "",
  );
  const [highInput, setHighInput] = useState(
    latest.high_threshold !== undefined ? String(latest.high_threshold) : "",
  );
  const [thresholdError, setThresholdError] = useState<string | null>(null);
  const [durationError, setDurationError] = useState<string | null>(null);
  const [clearFaultsOnReset, setClearFaultsOnReset] = useState(false);

  // Sync editor inputs when switching zones.
  useEffect(() => {
    setLowInput(latest.low_threshold !== undefined ? String(latest.low_threshold) : "");
    setHighInput(latest.high_threshold !== undefined ? String(latest.high_threshold) : "");
    setClearFaultsOnReset(false);
    setExpiry("");
    setCommandId("");
    setThresholdError(null);
    setDurationError(null);
  }, [zone.zone]); // eslint-disable-line react-hooks/exhaustive-deps

  const busy = (key: string) => Boolean(inFlightActions[`${zone.zone}:${key}`]);

  const handleManualWater = () => {
    const secs = Number(duration);
    if (!Number.isInteger(secs) || secs < 1 || secs > 16) {
      setDurationError("Enter a whole number between 1 and 16 seconds.");
      return;
    }
    setDurationError(null);
    void onSendCommand(zone.zone, {
      action: "manual_water",
      params: { duration_seconds: secs },
    });
  };

  const handleSaveThresholds = (e: React.FormEvent) => {
    e.preventDefault();
    const low = Number(lowInput);
    const high = Number(highInput);
    if (!lowInput.trim() || !highInput.trim() || !Number.isFinite(low) || !Number.isFinite(high)) {
      setThresholdError("Enter valid numbers for both thresholds.");
      return;
    }
    if (low < 0 || high > 100 || low >= high) {
      setThresholdError("Thresholds must satisfy 0 ≤ low < high ≤ 100.");
      return;
    }
    if ([low, high].some(value => Math.abs(value * 100 - Math.round(value * 100)) > 1e-8)
        || Math.round(low * 100) >= Math.round(high * 100)) {
      setThresholdError("Use at most two decimal places for each threshold.");
      return;
    }
    setThresholdError(null);
    void onSendCommand(zone.zone, {
      action: "set_thresholds",
      params: { low, high },
    });
  };

  return (
    <div className="space-y-4">
      <label className="flex items-center justify-between gap-2 text-xs">
        Command expiry
        <select value={expiry} onChange={e => setExpiry(e.target.value)}
          className="rounded-lg border border-[#D1C9BA] bg-white px-2 py-1.5">
          <option value="">Server default</option>
          {[1, 5, 10, 30, 60].map(s => <option value={s} key={s}>{s} seconds</option>)}
        </select>
      </label>
      {allowCommandId && <details className="text-xs">
        <summary className="cursor-pointer font-medium">Test duplicate commands</summary>
        <label className="mt-2 grid gap-1">Optional command ID
          <input value={commandId} onChange={e => setCommandId(e.target.value)}
            className="min-w-0 rounded-lg border border-[#D1C9BA] p-2" placeholder="UUID or blank for automatic" />
        </label>
        <button type="button" className="my-2 underline" onClick={() => setCommandId(crypto.randomUUID())}>
          Generate ID
        </button>
        <p>Repeat the same action with this ID to test deduplication. Clear the field for normal use.</p>
      </details>}
      <p className="text-xs text-[#4E564F]">Time to accept commands in this panel. Watering duration is separate.</p>
      <div>
        <div className="mb-2 flex items-center justify-between text-xs">
          <span className="font-medium text-[#143322]">Mode ({zoneLabel(zone.zone)})</span>
          <span className="text-[#6C7066] capitalize">Current: {mode}</span>
        </div>
        <div className="grid grid-cols-2 gap-2">
          <button
            type="button"
            disabled={busy("auto")}
            onClick={() => void onSendCommand(zone.zone, { action: "auto", params: {} })}
            className={[
              "inline-flex items-center justify-center gap-1.5 rounded-lg border px-3 py-2 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1C462F]/40 disabled:opacity-50",
              mode === "auto"
                ? "border-[#1C462F] bg-[#1C462F] text-white"
                : "border-[#D1C9BA] bg-white text-[#17281E] hover:bg-[#F0EDE5]",
            ].join(" ")}
          >
            <Play className="h-3.5 w-3.5" aria-hidden="true" />
            {busy("auto") ? "Pending…" : "Auto mode"}
          </button>
          <button
            type="button"
            disabled={busy("off")}
            onClick={() => void onSendCommand(zone.zone, { action: "off", params: {} })}
            className={[
              "inline-flex items-center justify-center gap-1.5 rounded-lg border px-3 py-2 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1C462F]/40 disabled:opacity-50",
              mode === "off"
                ? "border-[#4E564F] bg-[#4E564F] text-white"
                : "border-[#D1C9BA] bg-white text-[#17281E] hover:bg-[#F0EDE5]",
            ].join(" ")}
          >
            <Power className="h-3.5 w-3.5" aria-hidden="true" />
            {busy("off") ? "Pending…" : "Pump off"}
          </button>
        </div>
      </div>

      <div className="border-t border-[#F0EDE5] pt-3.5">
        <label htmlFor={`water-dur-${zone.zone}`} className="block text-xs font-medium text-[#143322]">
          Manual watering (1–16s)
        </label>
        <div className="mt-1.5 flex gap-2">
          <input
            id={`water-dur-${zone.zone}`}
            type="number"
            min={1}
            max={16}
            step={1}
            value={duration}
            onChange={(e) => setDuration(e.target.value)}
            className="w-20 rounded-lg border border-[#D1C9BA] bg-white px-2.5 py-1.5 text-sm text-[#17281E] tabular-nums focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1C462F]/40"
          />
          <button
            type="button"
            disabled={busy("manual_water")}
            onClick={handleManualWater}
            className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg border border-[#1C462F] bg-[#E5EFE9] px-3 py-1.5 text-xs font-semibold text-[#143322] hover:bg-[#D7E6DC] disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1C462F]/40"
          >
            <Droplets className="h-3.5 w-3.5" aria-hidden="true" />
            {busy("manual_water") ? "Pending…" : "Run pump"}
          </button>
        </div>
        {durationError && (
          <p className="mt-1 text-[11px] text-[#991B1B]" role="alert">{durationError}</p>
        )}
        <p className="mt-1 text-[11px] text-[#6C7066]">
          Interlocks still enforce invalid-soil halt, 8-tick cap, and 16s deadline.
        </p>
      </div>

      <form noValidate onSubmit={handleSaveThresholds} className="border-t border-[#F0EDE5] pt-3.5 space-y-2.5">
        <div className="flex items-center justify-between text-xs">
          <span className="font-medium text-[#143322]">Moisture thresholds (%)</span>
          <span className="text-[#6C7066] tabular-nums">
            Live: {latest.low_threshold ?? "—"}–{latest.high_threshold ?? "—"}%
          </span>
        </div>
        <div className="grid grid-cols-2 gap-2">
          <div>
            <label htmlFor={`low-${zone.zone}`} className="block text-[11px] text-[#6C7066] mb-1">
              Low (pump on)
            </label>
            <input
              id={`low-${zone.zone}`}
              type="number"
              min={0}
              max={100}
              step="0.01"
              value={lowInput}
              onChange={(e) => setLowInput(e.target.value)}
              className="w-full rounded-lg border border-[#D1C9BA] bg-white px-2.5 py-1.5 text-sm text-[#17281E] tabular-nums focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1C462F]/40"
            />
          </div>
          <div>
            <label htmlFor={`high-${zone.zone}`} className="block text-[11px] text-[#6C7066] mb-1">
              High (pump off)
            </label>
            <input
              id={`high-${zone.zone}`}
              type="number"
              min={0}
              max={100}
              step="0.01"
              value={highInput}
              onChange={(e) => setHighInput(e.target.value)}
              className="w-full rounded-lg border border-[#D1C9BA] bg-white px-2.5 py-1.5 text-sm text-[#17281E] tabular-nums focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1C462F]/40"
            />
          </div>
        </div>
        {thresholdError && (
          <p className="text-[11px] text-[#991B1B]" role="alert">{thresholdError}</p>
        )}
        <button
          type="submit"
          disabled={busy("set_thresholds")}
          className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg border border-[#D1C9BA] bg-white px-3 py-1.5 text-xs font-semibold text-[#143322] hover:bg-[#F0EDE5] disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1C462F]/40"
        >
          <Save className="h-3.5 w-3.5" aria-hidden="true" />
          {busy("set_thresholds") ? "Pending…" : "Save thresholds"}
        </button>
      </form>

      <div className="border-t border-[#F0EDE5] pt-3.5">
        {!compact && (
          <label className="mb-2 flex items-center gap-2 text-xs text-[#4E564F]">
            <input
              type="checkbox"
              checked={clearFaultsOnReset}
              onChange={(e) => setClearFaultsOnReset(e.target.checked)}
              className="rounded border-[#D1C9BA] text-[#1C462F] focus:ring-[#1C462F]"
            />
            Also clear active simulated faults on reset
          </label>
        )}
        <button
          type="button"
          disabled={busy("reset")}
          onClick={() =>
            void onSendCommand(zone.zone, {
              action: "reset",
              params: { clear_faults: compact ? false : clearFaultsOnReset },
            })
          }
          className={[
            "inline-flex w-full items-center justify-center gap-1.5 rounded-lg border px-3 py-2 text-xs font-semibold transition-colors disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1C462F]/40",
            locked
              ? "border-[#991B1B] bg-[#FEE2E2] text-[#991B1B] hover:bg-[#FCD5D5]"
              : "border-[#D1C9BA] bg-[#FBF9F5] text-[#4E564F] hover:bg-[#F0EDE5]",
          ].join(" ")}
        >
          <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
          {busy("reset") ? "Pending…" : locked ? "Reset timeout lockout" : "Reset controller"}
        </button>
      </div>
    </div>
  );
}
