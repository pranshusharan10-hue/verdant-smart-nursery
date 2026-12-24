import { useCallback, useEffect, useRef, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { RefreshCw } from "lucide-react";
import { getIrrigationAnalytics } from "../api";
import { zoneLabel } from "../format";
import type { IrrigationAnalyticsResponse } from "../types";
import { Pill } from "./StatusBadges";

const SCHEDULE_PRESETS = [
  { id: "12-2", label: "Every 12 ticks × 2", period: 12, run: 2 },
  { id: "24-3", label: "Every 24 ticks × 3", period: 24, run: 3 },
  { id: "6-1", label: "Every 6 ticks × 1", period: 6, run: 1 },
] as const;

export function IrrigationComparison() {
  const [ticks, setTicks] = useState(288);
  const [flow, setFlow] = useState("0.25");
  const [scheduleId, setScheduleId] = useState<string>("12-2");
  const [rainProb, setRainProb] = useState("0.0");
  const [data, setData] = useState<IrrigationAnalyticsResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const reqIdRef = useRef(0);

  const loadComparison = useCallback(
    async (opts?: { ticks?: number; flow?: string; scheduleId?: string; rainProb?: string }) => {
      const nextTicks = opts?.ticks ?? ticks;
      const nextFlow = Number(opts?.flow ?? flow);
      const nextRain = Number(opts?.rainProb ?? rainProb);
      const preset =
        SCHEDULE_PRESETS.find((p) => p.id === (opts?.scheduleId ?? scheduleId)) ?? SCHEDULE_PRESETS[0];

      if (!Number.isFinite(nextFlow) || nextFlow <= 0 || nextFlow > 10) {
        setError("Assumed flow must be between 0.01 and 10 L/tick.");
        return;
      }
      if (!Number.isFinite(nextRain) || nextRain < 0 || nextRain > 0.5) {
        setError("Rain probability must be between 0 and 0.5.");
        return;
      }

      if (abortRef.current) abortRef.current.abort();
      const controller = new AbortController();
      abortRef.current = controller;
      const reqId = ++reqIdRef.current;

      setLoading(true);
      setError(null);
      try {
        const res = await getIrrigationAnalytics(
          {
            ticks: nextTicks,
            flowLPerTick: nextFlow,
            rainProbability: nextRain,
            schedulePeriodTicks: preset.period,
            scheduleRunTicks: preset.run,
          },
          controller.signal,
        );
        if (controller.signal.aborted || reqId !== reqIdRef.current) return;
        setData(res);
      } catch (err) {
        if (controller.signal.aborted || reqId !== reqIdRef.current) return;
        setError(err instanceof Error ? err.message : "Failed to load irrigation comparison");
      } finally {
        if (reqId === reqIdRef.current) {
          setLoading(false);
          abortRef.current = null;
        }
      }
    },
    [flow, rainProb, scheduleId, ticks],
  );

  useEffect(() => {
    void loadComparison();
    return () => {
      reqIdRef.current += 1;
      if (abortRef.current) abortRef.current.abort();
    };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const chartData = (data?.zones ?? []).map((z) => ({
    zone: zoneLabel(z.zone),
    Threshold: z.threshold.simulated_volume_l,
    Fixed: z.fixed.simulated_volume_l,
  }));

  return (
    <section
      aria-label="Irrigation usage and baseline comparison"
      className="rounded-xl border border-[#E4DFD4] bg-white p-5 shadow-[0_1px_2px_rgba(20,51,34,0.04)] space-y-4"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-sm font-semibold text-[#143322]">
              Simulated Irrigation Usage &amp; Baseline Comparison
            </h2>
            <Pill tone="neutral">Assumed model only</Pill>
          </div>
          <p className="mt-0.5 text-xs text-[#6C7066]">
            Identical seeded weather, starting soil, evaporation, and assumed flow per tick. No real-world water-saving claims.
          </p>
        </div>
        <button
          type="button"
          disabled={loading}
          onClick={() => void loadComparison()}
          className="inline-flex items-center gap-1.5 rounded-lg border border-[#1C462F] bg-[#E5EFE9] px-3 py-1.5 text-xs font-semibold text-[#143322] hover:bg-[#D7E6DC] disabled:opacity-50"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} aria-hidden="true" />
          Compare
        </button>
      </div>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4 text-xs">
        <div>
          <label htmlFor="cmp-ticks" className="block text-[11px] text-[#6C7066] mb-1">
            Simulation horizon
          </label>
          <select
            id="cmp-ticks"
            value={ticks}
            onChange={(e) => setTicks(Number(e.target.value))}
            className="w-full rounded-lg border border-[#D1C9BA] bg-white px-2.5 py-1.5 text-xs text-[#17281E]"
          >
            <option value={144}>144 ticks (1 sim day)</option>
            <option value={288}>288 ticks (2 sim days)</option>
            <option value={576}>576 ticks (4 sim days)</option>
          </select>
        </div>

        <div>
          <label htmlFor="cmp-schedule" className="block text-[11px] text-[#6C7066] mb-1">
            Fixed schedule baseline
          </label>
          <select
            id="cmp-schedule"
            value={scheduleId}
            onChange={(e) => setScheduleId(e.target.value)}
            className="w-full rounded-lg border border-[#D1C9BA] bg-white px-2.5 py-1.5 text-xs text-[#17281E]"
          >
            {SCHEDULE_PRESETS.map((p) => (
              <option key={p.id} value={p.id}>{p.label}</option>
            ))}
          </select>
        </div>

        <div>
          <label htmlFor="cmp-flow" className="block text-[11px] text-[#6C7066] mb-1">
            Assumed flow (L / tick)
          </label>
          <input
            id="cmp-flow"
            type="number"
            min={0.05}
            max={10}
            step={0.05}
            value={flow}
            onChange={(e) => setFlow(e.target.value)}
            className="w-full rounded-lg border border-[#D1C9BA] bg-white px-2.5 py-1.5 text-xs text-[#17281E] tabular-nums"
          />
        </div>

        <div>
          <label htmlFor="cmp-rain" className="block text-[11px] text-[#6C7066] mb-1">
            Rain probability (0–0.5)
          </label>
          <input
            id="cmp-rain"
            type="number"
            min={0}
            max={0.5}
            step={0.05}
            value={rainProb}
            onChange={(e) => setRainProb(e.target.value)}
            className="w-full rounded-lg border border-[#D1C9BA] bg-white px-2.5 py-1.5 text-xs text-[#17281E] tabular-nums"
          />
        </div>
      </div>

      {error && (
        <div role="alert" className="rounded-lg border border-[#F5B7B7] bg-[#FEE2E2] px-3 py-2 text-xs text-[#991B1B]">
          {error}
        </div>
      )}

      {data && (
        <>
          <div style={{ width: "100%", height: 220 }}>
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={chartData} margin={{ top: 8, right: 12, left: -12, bottom: 2 }}>
                <CartesianGrid stroke="#ECE8DF" strokeDasharray="3 3" vertical={false} />
                <XAxis dataKey="zone" tick={{ fontSize: 11, fill: "#4E564F" }} tickLine={false} axisLine={{ stroke: "#E4DFD4" }} />
                <YAxis tick={{ fontSize: 11, fill: "#6C7066" }} tickLine={false} axisLine={false} unit=" L" />
                <Tooltip contentStyle={{ backgroundColor: "#fff", borderColor: "#E4DFD4", borderRadius: 8, fontSize: 12 }} />
                <Legend wrapperStyle={{ fontSize: 11, color: "#4E564F" }} />
                <Bar dataKey="Threshold" name="Threshold (L)" fill="#1C462F" radius={[4, 4, 0, 0]} isAnimationActive={false} />
                <Bar dataKey="Fixed" name="Fixed schedule (L)" fill="#A8A08F" radius={[4, 4, 0, 0]} isAnimationActive={false} />
              </BarChart>
            </ResponsiveContainer>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full min-w-[740px] border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-[#E4DFD4] text-[11px] font-semibold uppercase tracking-wide text-[#6C7066]">
                  <th className="py-2 pr-3">Zone</th>
                  <th className="py-2 pr-3">Live DB Usage (sim)</th>
                  <th className="py-2 pr-3">Threshold Model</th>
                  <th className="py-2 pr-3">Fixed Baseline</th>
                  <th className="py-2 pr-3">Volume Diff</th>
                  <th className="py-2">Below Target Diff</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#F0EDE5] tabular-nums">
                {data.zones.map((z) => (
                  <tr key={z.zone} className="hover:bg-[#FBF9F5]">
                    <td className="py-2.5 pr-3 font-medium text-[#143322]">
                      {zoneLabel(z.zone)}
                      <div className="text-[10px] font-normal text-[#6C7066]">
                        Band {z.low_threshold}–{z.high_threshold}%
                      </div>
                    </td>
                    <td className="py-2.5 pr-3 text-[#4E564F]">
                      {z.persisted_simulated_usage.simulated_volume_l.toFixed(2)} L
                      <div className="text-[10px] text-[#6C7066]">
                        {z.persisted_simulated_usage.pump_on_ticks} ticks · {z.persisted_simulated_usage.pump_cycles} cycles
                      </div>
                    </td>
                    <td className="py-2.5 pr-3 text-[#143322]">
                      {z.threshold.simulated_volume_l.toFixed(2)} L
                      <div className="text-[10px] text-[#6C7066]">
                        {z.threshold.pump_runtime_ticks}t · {z.threshold.pump_cycles}c · {z.threshold.pct_time_below_target}% low
                      </div>
                    </td>
                    <td className="py-2.5 pr-3 text-[#4E564F]">
                      {z.fixed.simulated_volume_l.toFixed(2)} L
                      <div className="text-[10px] text-[#6C7066]">
                        {z.fixed.pump_runtime_ticks}t · {z.fixed.pump_cycles}c · {z.fixed.pct_time_below_target}% low
                      </div>
                    </td>
                    <td className="py-2.5 pr-3 font-medium">
                      {z.delta.volume_percent_diff !== null
                        ? `${z.delta.volume_percent_diff > 0 ? "+" : ""}${z.delta.volume_percent_diff.toFixed(1)}%`
                        : "—"}
                      <div className="text-[10px] font-normal text-[#6C7066]">
                        {z.delta.volume_l > 0 ? "+" : ""}{z.delta.volume_l.toFixed(2)} L
                      </div>
                    </td>
                    <td className="py-2.5">
                      {z.delta.below_target_percent_diff !== null
                        ? `${z.delta.below_target_percent_diff > 0 ? "+" : ""}${z.delta.below_target_percent_diff.toFixed(1)}%`
                        : `${z.delta.ticks_below_target} ticks`}
                      <div className="text-[10px] text-[#6C7066]">
                        {z.threshold.ticks_below_target} vs {z.fixed.ticks_below_target} ticks
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="text-[11px] text-[#6C7066]">{data.disclaimer}</p>
        </>
      )}
    </section>
  );
}
