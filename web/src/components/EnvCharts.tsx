import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { formatShortClock } from "../format";
import type { TelemetryReading } from "../types";

export function TempHumidityChart({
  readings,
  height = 240,
}: {
  readings: TelemetryReading[];
  height?: number;
}) {
  if (readings.length === 0) {
    return (
      <div
        className="flex items-center justify-center rounded-lg border border-dashed border-[#D1C9BA] bg-[#FBF9F5] text-sm text-[#6C7066]"
        style={{ height }}
      >
        No climate readings loaded
      </div>
    );
  }
  const data = readings.map((r) => ({
    timeLabel: formatShortClock(r.timestamp),
    temp: r.temperature_c,
    humidity: r.humidity_percent,
  }));
  return (
    <div style={{ width: "100%", height }}>
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={data} margin={{ top: 8, right: 10, left: -14, bottom: 2 }}>
          <CartesianGrid stroke="#ECE8DF" strokeDasharray="3 3" vertical={false} />
          <XAxis dataKey="timeLabel" tick={{ fontSize: 11, fill: "#6C7066" }} tickLine={false} axisLine={{ stroke: "#E4DFD4" }} minTickGap={30} />
          <YAxis yAxisId="temp" domain={[15, 38]} ticks={[15, 20, 25, 30, 35]} tick={{ fontSize: 11, fill: "#6C7066" }} tickLine={false} axisLine={false} unit="°" />
          <YAxis yAxisId="hum" orientation="right" domain={[0, 100]} ticks={[0, 25, 50, 75, 100]} tick={{ fontSize: 11, fill: "#6C7066" }} tickLine={false} axisLine={false} unit="%" />
          <Tooltip
            contentStyle={{
              backgroundColor: "#fff",
              borderColor: "#E4DFD4",
              borderRadius: 8,
              fontSize: 12,
            }}
          />
          <Legend wrapperStyle={{ fontSize: 11, color: "#4E564F", paddingTop: 6 }} />
          <ReferenceLine yAxisId="temp" y={30} stroke="#B45309" strokeDasharray="4 4" strokeWidth={1} />
          <Line yAxisId="temp" type="monotone" dataKey="temp" name="Temp (°C)" stroke="#B45309" strokeWidth={2} dot={false} isAnimationActive={false} />
          <Line yAxisId="hum" type="monotone" dataKey="humidity" name="Humidity (%)" stroke="#255A3D" strokeWidth={2} dot={false} isAnimationActive={false} />
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}

export function AirAndLightCharts({ readings }: { readings: TelemetryReading[] }) {
  if (readings.length === 0) {
    return (
      <div className="flex h-48 items-center justify-center rounded-lg border border-dashed border-[#D1C9BA] bg-[#FBF9F5] text-sm text-[#6C7066]">
        No air or light readings loaded
      </div>
    );
  }
  const data = readings.map((r) => ({
    timeLabel: formatShortClock(r.timestamp),
    mq135: r.mq135_raw,
    baseline: r.mq135_baseline ?? null,
    ldr: r.ldr_raw,
  }));

  return (
    <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
      <div className="rounded-xl border border-[#E4DFD4] bg-white p-5 shadow-[0_1px_2px_rgba(20,51,34,0.04)]">
        <div className="mb-3 flex items-center justify-between gap-2">
          <div>
            <h3 className="text-sm font-semibold text-[#143322]">MQ-135 Air Response</h3>
            <p className="text-xs text-[#6C7066]">Raw relative ADC (0–4095) vs rolling baseline</p>
          </div>
        </div>
        <div style={{ width: "100%", height: 220 }}>
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={data} margin={{ top: 8, right: 12, left: -12, bottom: 2 }}>
              <CartesianGrid stroke="#ECE8DF" strokeDasharray="3 3" vertical={false} />
              <XAxis dataKey="timeLabel" tick={{ fontSize: 11, fill: "#6C7066" }} tickLine={false} axisLine={{ stroke: "#E4DFD4" }} minTickGap={30} />
              <YAxis domain={["auto", "auto"]} tick={{ fontSize: 11, fill: "#6C7066" }} tickLine={false} axisLine={false} />
              <Tooltip contentStyle={{ backgroundColor: "#fff", borderColor: "#E4DFD4", borderRadius: 8, fontSize: 12 }} />
              <Legend wrapperStyle={{ fontSize: 11, color: "#4E564F", paddingTop: 6 }} />
              <Line type="monotone" dataKey="mq135" name="MQ-135 raw" stroke="#1C462F" strokeWidth={1.75} dot={false} isAnimationActive={false} />
              <Line type="monotone" dataKey="baseline" name="Baseline" stroke="#8A8273" strokeDasharray="4 4" strokeWidth={1.5} dot={false} isAnimationActive={false} />
            </LineChart>
          </ResponsiveContainer>
        </div>
      </div>

      <div className="rounded-xl border border-[#E4DFD4] bg-white p-5 shadow-[0_1px_2px_rgba(20,51,34,0.04)]">
        <div className="mb-3 flex items-center justify-between gap-2">
          <div>
            <h3 className="text-sm font-semibold text-[#143322]">Ambient Light (LDR)</h3>
            <p className="text-xs text-[#6C7066]">Raw ADC (0–4095); grow light engages below 1800 in daytime</p>
          </div>
        </div>
        <div style={{ width: "100%", height: 220 }}>
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={data} margin={{ top: 8, right: 12, left: -12, bottom: 2 }}>
              <CartesianGrid stroke="#ECE8DF" strokeDasharray="3 3" vertical={false} />
              <XAxis dataKey="timeLabel" tick={{ fontSize: 11, fill: "#6C7066" }} tickLine={false} axisLine={{ stroke: "#E4DFD4" }} minTickGap={30} />
              <YAxis domain={[0, 4095]} ticks={[0, 1024, 2048, 3072, 4095]} tick={{ fontSize: 11, fill: "#6C7066" }} tickLine={false} axisLine={false} />
              <Tooltip contentStyle={{ backgroundColor: "#fff", borderColor: "#E4DFD4", borderRadius: 8, fontSize: 12 }} />
              <ReferenceLine y={1800} stroke="#B45309" strokeDasharray="4 4" strokeWidth={1.2} />
              <Line type="monotone" dataKey="ldr" name="LDR raw" stroke="#6B7F3F" strokeWidth={2} dot={false} isAnimationActive={false} />
            </LineChart>
          </ResponsiveContainer>
        </div>
      </div>
    </div>
  );
}
