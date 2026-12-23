import { CheckCircle2, Clock, Loader2, Play, RotateCcw, XCircle } from "lucide-react";
import { formatUtcTime } from "../format";
import type { DemoStatus } from "../types";
import { Pill } from "./StatusBadges";

interface DemoPanelProps {
  demo: DemoStatus | null;
  mqttConnected: boolean | null;
  onStart: () => Promise<DemoStatus | null>;
  onRestore: () => Promise<DemoStatus | null>;
}

export function DemoPanel({ demo, mqttConnected, onStart, onRestore }: DemoPanelProps) {
  const status = demo?.status ?? "idle";
  const running = status === "running";
  const restoring = status === "restoring";
  const busy = running || restoring;
  const canRestore = Boolean(demo?.restore_available || running || status === "passed" || status === "failed");
  const ev = demo?.evidence ?? {};

  const statusTone =
    status === "passed" || status === "restored"
      ? "ok"
      : status === "failed"
        ? "danger"
        : busy
          ? "warn"
          : "neutral";

  const statusLabel =
    status === "idle"
      ? "Ready"
      : status === "running"
        ? "Running"
        : status === "restoring"
          ? "Restoring"
          : status === "passed"
            ? "PASS"
            : status === "failed"
              ? "FAIL"
              : "Restored";

  const metrics: Array<[string, string]> = [
    ["Blackout started", formatUtcTime(typeof ev.blackout_started_at === "string" ? ev.blackout_started_at : null)],
    ["Stale detected", formatUtcTime(typeof ev.stale_detected_at === "string" ? ev.stale_detected_at : null)],
    [
      "Local pump cutoff",
      typeof ev.local_cutoff_at === "string"
        ? `${formatUtcTime(ev.local_cutoff_at)}${typeof ev.local_cutoff_elapsed_seconds === "number" ? ` (${ev.local_cutoff_elapsed_seconds.toFixed(1)}s)` : ""}`
        : "—",
    ],
    [
      "Recovery duration",
      typeof ev.recovery_duration_seconds === "number" ? `${ev.recovery_duration_seconds.toFixed(1)}s` : "—",
    ],
    [
      "Suppressed ticks",
      typeof ev.suppressed_ticks === "number" ? String(ev.suppressed_ticks) : "—",
    ],
    [
      "Locked cmd result",
      typeof ev.lockout_command_status === "string"
        ? `${ev.lockout_command_status}${typeof ev.lockout_command_reason === "string" ? ` (${ev.lockout_command_reason})` : ""}`
        : "—",
    ],
  ];

  return (
    <section
      aria-label="Guided failure demonstration"
      className="rounded-xl border border-[#E4DFD4] bg-white p-5 shadow-[0_1px_2px_rgba(20,51,34,0.04)]"
    >
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-[#F0EDE5] pb-4">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-sm font-semibold text-[#143322]">
              Guided Failure Demo — Dry Tomato / No-Flow Blackout
            </h2>
            <Pill tone={statusTone}>{statusLabel}</Pill>
            {demo?.summary && (
              <Pill tone={demo.summary === "PASS" ? "ok" : "danger"}>
                Result: {demo.summary}
              </Pill>
            )}
          </div>
          <p className="mt-1 text-xs text-[#6C7066]">
            Sets Tomato dry with no-flow active, starts irrigation, triggers a 20s telemetry blackout (&gt;16s timeout), verifies stale state while other zones stay live, then checks timestamped local cutoff and lockout after reconnection.
          </p>
        </div>

        <div className="flex shrink-0 flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={busy || mqttConnected === false}
            onClick={() => void onStart()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-[#1C462F] bg-[#1C462F] px-3.5 py-2 text-xs font-semibold text-white hover:bg-[#143322] disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1C462F]/40"
          >
            {running ? <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" /> : <Play className="h-3.5 w-3.5" aria-hidden="true" />}
            {running ? "Demo running…" : "Start Demo"}
          </button>

          <button
            type="button"
            disabled={restoring || (!canRestore) || mqttConnected === false}
            onClick={() => void onRestore()}
            className={[
              "inline-flex items-center gap-1.5 rounded-lg border px-3.5 py-2 text-xs font-semibold transition-colors disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1C462F]/40",
              status === "passed" || status === "failed"
                ? "border-[#1C462F] bg-[#E5EFE9] text-[#143322] hover:bg-[#D7E6DC]"
                : "border-[#D1C9BA] bg-white text-[#4E564F] hover:bg-[#F0EDE5]",
            ].join(" ")}
          >
            {restoring ? <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" /> : <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />}
            {restoring ? "Restoring…" : "Restore"}
          </button>
        </div>
      </div>

      {demo?.failure_explanation && (
        <div role="alert" className="mt-4 rounded-lg border border-[#F5B7B7] bg-[#FEE2E2] px-3.5 py-2.5 text-xs text-[#991B1B]">
          <span className="font-semibold">Failure explanation:</span> {demo.failure_explanation}
        </div>
      )}

      <div className="mt-4 grid grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-6">
        {metrics.map(([label, val]) => (
          <div key={label} className="rounded-lg bg-[#F6F4EE] px-3 py-2">
            <div className="text-[11px] text-[#6C7066]">{label}</div>
            <div className="mt-0.5 text-xs font-semibold text-[#143322] tabular-nums truncate" title={val}>
              {val}
            </div>
          </div>
        ))}
      </div>

      <ol className="mt-4 divide-y divide-[#F0EDE5]">
        {(demo?.steps ?? []).map((step, idx) => {
          const Icon =
            step.status === "pass"
              ? CheckCircle2
              : step.status === "fail"
                ? XCircle
                : step.status === "running"
                  ? Loader2
                  : Clock;
          const color =
            step.status === "pass"
              ? "text-[#1C462F]"
              : step.status === "fail"
                ? "text-[#991B1B]"
                : step.status === "running"
                  ? "text-[#92400E]"
                  : "text-[#8A8273]";

          return (
            <li key={step.id} className="flex flex-wrap items-start gap-3 py-2.5 text-xs">
              <Icon
                className={`mt-0.5 h-4 w-4 shrink-0 ${color} ${step.status === "running" ? "animate-spin" : ""}`}
                aria-hidden="true"
              />
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-semibold text-[#143322]">
                    {idx + 1}. {step.label}
                  </span>
                  <span className="text-[11px] uppercase tracking-wide text-[#6C7066]">
                    {step.status}
                  </span>
                </div>
                <div className="mt-0.5 text-[#6C7066]">
                  <span className="font-medium text-[#4E564F]">Expected:</span> {step.expected}
                </div>
                {step.observed && (
                  <div className="mt-0.5 text-[#17281E]">
                    <span className="font-medium text-[#4E564F]">Observed:</span> {step.observed}
                  </div>
                )}
              </div>
              <time className="shrink-0 text-[11px] text-[#6C7066] tabular-nums">
                {step.completed_at ? formatUtcTime(step.completed_at) : step.started_at ? formatUtcTime(step.started_at) : "—"}
              </time>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
