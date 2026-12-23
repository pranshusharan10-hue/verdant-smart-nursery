import {
  Area,
  AreaChart,
  CartesianGrid,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { formatShortClock, formatUtcDateTime } from "../format";
import type { TelemetryReading } from "../types";

interface SoilChartProps {
  readings: TelemetryReading[];
  lowThreshold?: number;
  highThreshold?: number;
  height?: number;
  stale?: boolean;
}

export function SoilChart({
  readings,
  lowThreshold,
  highThreshold,
  height = 280,
  stale = false,
}: SoilChartProps) {
  if (readings.length === 0) {
    return (
      <div
        className="flex items-center justify-center rounded-lg border border-dashed border-[#D1C9BA] bg-[#FBF9F5] text-sm text-[#6C7066]"
        style={{ height }}
      >
        Waiting for persisted readings…
      </div>
    );
  }

  const data = readings.map((r) => ({
    timeLabel: formatShortClock(r.timestamp),
    timestamp: r.timestamp,
    seq: r.seq,
    soil: r.soil_percent,
    pump: r.pump_on ? "ON" : "OFF",
    reason: r.reason,
  }));

  return (
    <div style={{ width: "100%", height }}>
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={data} margin={{ top: 10, right: 64, left: -12, bottom: 2 }}>
          <defs>
            <linearGradient id="verdantSoilFill" x1="0" y1="0" x2="0" y2="1">
              <stop offset="5%" stopColor={stale ? "#B45309" : "#1C462F"} stopOpacity={0.18} />
              <stop offset="95%" stopColor={stale ? "#B45309" : "#1C462F"} stopOpacity={0.01} />
            </linearGradient>
          </defs>
          <CartesianGrid stroke="#ECE8DF" strokeDasharray="3 3" vertical={false} />
          <XAxis
            dataKey="timeLabel"
            tick={{ fontSize: 11, fill: "#6C7066" }}
            tickLine={false}
            axisLine={{ stroke: "#E4DFD4" }}
            minTickGap={28}
          />
          <YAxis
            domain={[0, 100]}
            ticks={[0, 25, 50, 75, 100]}
            tick={{ fontSize: 11, fill: "#6C7066" }}
            tickLine={false}
            axisLine={false}
            unit="%"
          />
          <Tooltip
            content={({ active, payload }) => {
              if (!active || !payload || payload.length === 0) return null;
              const p = payload[0].payload as (typeof data)[number];
              return (
                <div className="rounded-lg border border-[#E4DFD4] bg-white px-3 py-2 text-xs shadow-sm">
                  <div className="font-semibold text-[#143322] tabular-nums">
                    {p.soil === null ? "Invalid soil reading" : `${p.soil.toFixed(2)}% soil`}
                  </div>
                  <div className="mt-0.5 text-[#4E564F] tabular-nums">
                    {formatUtcDateTime(p.timestamp)}
                  </div>
                  <div className="mt-1 flex items-center gap-3 text-[11px] text-[#6C7066] tabular-nums">
                    <span>Seq #{p.seq}</span>
                    <span>Pump {p.pump}</span>
                    <span>{p.reason}</span>
                  </div>
                </div>
              );
            }}
          />
          {lowThreshold !== undefined && (
            <ReferenceLine
              y={lowThreshold}
              stroke="#B45309"
              strokeDasharray="4 4"
              strokeWidth={1.25}
              label={{
                value: `Low ${lowThreshold}%`,
                position: "right",
                fill: "#92400E",
                fontSize: 10,
                fontWeight: 500,
              }}
            />
          )}
          {highThreshold !== undefined && (
            <ReferenceLine
              y={highThreshold}
              stroke="#255A3D"
              strokeDasharray="4 4"
              strokeWidth={1.25}
              label={{
                value: `High ${highThreshold}%`,
                position: "right",
                fill: "#143322",
                fontSize: 10,
                fontWeight: 500,
              }}
            />
          )}
          <Area
            type="monotone"
            dataKey="soil"
            stroke={stale ? "#B45309" : "#1C462F"}
            strokeWidth={2}
            fill="url(#verdantSoilFill)"
            connectNulls={false}
            isAnimationActive={false}
            activeDot={{ r: 4, fill: stale ? "#B45309" : "#1C462F", strokeWidth: 0 }}
          />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  );
}
