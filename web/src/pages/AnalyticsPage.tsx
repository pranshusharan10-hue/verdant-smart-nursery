import { useCallback, useEffect, useRef, useState } from "react";
import { RefreshCw } from "lucide-react";
import { zoneLabel } from "../format";
import type { HistoryResponse, TelemetryReading, ZoneSnapshot } from "../types";
import { AirAndLightCharts, TempHumidityChart } from "../components/EnvCharts";
import { IrrigationComparison } from "../components/IrrigationComparison";
import { SoilChart } from "../components/SoilChart";
import { ZoneSelector } from "../components/ZoneSelector";

const LIMIT_OPTIONS = [60, 120, 240, 480] as const;

export function AnalyticsPage({
  zones,
  selectedZone,
  onSelectZone,
  liveReadings,
  loadZoneHistory,
}: {
  zones: ZoneSnapshot[];
  selectedZone: ZoneSnapshot;
  onSelectZone: (zone: string) => void;
  liveReadings: TelemetryReading[];
  loadZoneHistory: (zone: string, limit: number, signal?: AbortSignal) => Promise<HistoryResponse>;
}) {
  const [limit, setLimit] = useState<number>(120);
  const [series, setSeries] = useState<TelemetryReading[]>(liveReadings);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [hasMore, setHasMore] = useState(false);
  const abortRef = useRef<AbortController | null>(null);
  const reqIdRef = useRef(0);

  const cancelInFlight = useCallback(() => {
    if (abortRef.current) {
      abortRef.current.abort();
      abortRef.current = null;
    }
  }, []);

  const fetchWindow = useCallback(
    async (zone: string, winLimit: number) => {
      cancelInFlight();
      const reqId = ++reqIdRef.current;
      const controller = new AbortController();
      abortRef.current = controller;
      setLoading(true);
      setErr(null);
      try {
        const res = await loadZoneHistory(zone, winLimit, controller.signal);
        if (controller.signal.aborted || reqId !== reqIdRef.current) return;
        const ascending = [...res.items].sort((a, b) => a.id - b.id);
        setSeries(ascending);
        setHasMore(res.has_more);
      } catch (e) {
        if (controller.signal.aborted || reqId !== reqIdRef.current) return;
        setErr(e instanceof Error ? e.message : "Failed to load history");
      } finally {
        if (reqId === reqIdRef.current) {
          setLoading(false);
          abortRef.current = null;
        }
      }
    },
    [cancelInFlight, loadZoneHistory],
  );

  useEffect(() => {
    if (limit <= 120) {
      reqIdRef.current += 1;
      cancelInFlight();
      setSeries(liveReadings);
      setHasMore(false);
      setLoading(false);
      setErr(null);
      return;
    }
    setSeries([]);
    setHasMore(false);
    void fetchWindow(selectedZone.zone, limit);
    return () => {
      reqIdRef.current += 1;
      cancelInFlight();
    };
  }, [selectedZone.zone, limit, fetchWindow, cancelInFlight]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (limit <= 120) {
      setSeries(liveReadings);
    }
  }, [liveReadings, limit]);

  useEffect(() => {
    return () => {
      reqIdRef.current += 1;
      cancelInFlight();
    };
  }, [cancelInFlight]);

  const validSoil = series.filter((r) => r.soil_percent !== null).map((r) => r.soil_percent as number);
  const avgSoil = validSoil.length ? validSoil.reduce((a, b) => a + b, 0) / validSoil.length : null;
  const avgTemp = series.length ? series.reduce((a, r) => a + r.temperature_c, 0) / series.length : null;
  const avgHumidity = series.length ? series.reduce((a, r) => a + r.humidity_percent, 0) / series.length : null;
  const pumpDuty = series.length ? (series.filter((r) => r.pump_on).length / series.length) * 100 : null;

  return (
    <div className="space-y-5">
      <ZoneSelector
        zones={zones}
        selectedZone={selectedZone.zone}
        onSelect={onSelectZone}
      />

      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#E4DFD4] bg-white px-4 py-3 shadow-[0_1px_2px_rgba(20,51,34,0.04)]">
        <div className="text-xs text-[#4E564F]">
          <span className="font-semibold text-[#143322]">{zoneLabel(selectedZone.zone)}</span>{" "}
          · Showing <span className="font-medium tabular-nums">{series.length}</span> readings
          {hasMore ? " (older records available in DB)" : ""}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div className="inline-flex rounded-lg border border-[#E4DFD4] bg-[#F6F4EE] p-0.5" role="group" aria-label="History window size">
            {LIMIT_OPTIONS.map((opt) => (
              <button
                key={opt}
                type="button"
                onClick={() => setLimit(opt)}
                className={[
                  "rounded-md px-2.5 py-1 text-xs font-medium tabular-nums transition-colors",
                  limit === opt
                    ? "bg-white text-[#143322] shadow-xs"
                    : "text-[#6C7066] hover:text-[#17281E]",
                ].join(" ")}
              >
                {opt} pts
              </button>
            ))}
          </div>
          <button
            type="button"
            onClick={() => void fetchWindow(selectedZone.zone, limit)}
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded-lg border border-[#D1C9BA] bg-white px-2.5 py-1.5 text-xs font-medium text-[#143322] hover:bg-[#F0EDE5] disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} aria-hidden="true" />
            Reload
          </button>
        </div>
      </div>

      {err && (
        <div role="alert" className="rounded-lg border border-[#F5B7B7] bg-[#FEE2E2] px-4 py-2.5 text-xs text-[#991B1B]">
          {err}
        </div>
      )}

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {[
          ["Avg soil moisture", avgSoil !== null ? `${avgSoil.toFixed(1)}%` : "—"],
          ["Avg temperature", avgTemp !== null ? `${avgTemp.toFixed(1)}°C` : "—"],
          ["Avg humidity", avgHumidity !== null ? `${avgHumidity.toFixed(1)}%` : "—"],
          ["Pump duty cycle", pumpDuty !== null ? `${pumpDuty.toFixed(1)}%` : "—"],
        ].map(([label, value]) => (
          <div key={label} className="rounded-xl border border-[#E4DFD4] bg-white px-4 py-3 shadow-[0_1px_2px_rgba(20,51,34,0.04)]">
            <div className="text-xs text-[#6C7066]">{label}</div>
            <div className="mt-1 text-xl font-semibold text-[#143322] tabular-nums">{value}</div>
          </div>
        ))}
      </div>

      <section className="rounded-xl border border-[#E4DFD4] bg-white p-5 shadow-[0_1px_2px_rgba(20,51,34,0.04)]">
        <div className="mb-3">
          <h2 className="text-sm font-semibold text-[#143322]">Soil moisture with hysteresis thresholds</h2>
          <p className="text-xs text-[#6C7066]">Dashed lines show current low/high control band; gaps reflect null sensor reads</p>
        </div>
        <SoilChart
          readings={series}
          lowThreshold={selectedZone.latest.low_threshold}
          highThreshold={selectedZone.latest.high_threshold}
          stale={selectedZone.stale}
          height={280}
        />
      </section>

      <section className="rounded-xl border border-[#E4DFD4] bg-white p-5 shadow-[0_1px_2px_rgba(20,51,34,0.04)]">
        <div className="mb-3">
          <h2 className="text-sm font-semibold text-[#143322]">Temperature and humidity</h2>
          <p className="text-xs text-[#6C7066]">Amber reference line marks 30°C high-temperature warning threshold</p>
        </div>
        <TempHumidityChart readings={series} height={260} />
      </section>

      <AirAndLightCharts readings={series} />

      <IrrigationComparison />
    </div>
  );
}
