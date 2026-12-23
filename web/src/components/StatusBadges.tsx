import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  Droplets,
  Lock,
  Sun,
  XCircle,
} from "lucide-react";
import type { AlertSeverity, CommandStatus } from "../types";

export function Pill({
  tone,
  children,
  className = "",
}: {
  tone: "ok" | "warn" | "danger" | "neutral" | "info";
  children: React.ReactNode;
  className?: string;
}) {
  const styles: Record<string, string> = {
    ok: "bg-[#E5EFE9] text-[#143322] border-[#C8DED1]",
    warn: "bg-[#FEF3C7] text-[#92400E] border-[#F5D08A]",
    danger: "bg-[#FEE2E2] text-[#991B1B] border-[#F5B7B7]",
    info: "bg-[#EEF2F6] text-[#334155] border-[#CBD5E1]",
    neutral: "bg-[#F0EDE5] text-[#4E564F] border-[#E4DFD4]",
  };
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-medium whitespace-nowrap ${styles[tone]} ${className}`}
    >
      {children}
    </span>
  );
}

export function StaleBadge({ stale }: { stale: boolean }) {
  if (!stale) {
    return <Pill tone="ok">Fresh</Pill>;
  }
  return (
    <Pill tone="warn">
      <Clock className="h-3 w-3" aria-hidden="true" />
      Stale
    </Pill>
  );
}

export function LockBadge({ locked }: { locked: boolean }) {
  if (!locked) return null;
  return (
    <Pill tone="danger">
      <Lock className="h-3 w-3" aria-hidden="true" />
      Timeout lock
    </Pill>
  );
}

export function PumpBadge({ on, reason }: { on: boolean; reason?: string }) {
  if (reason === "timeout_lock") {
    return (
      <Pill tone="danger">
        <Lock className="h-3 w-3" aria-hidden="true" />
        Locked off
      </Pill>
    );
  }
  if (reason === "invalid_soil") {
    return (
      <Pill tone="warn">
        <AlertTriangle className="h-3 w-3" aria-hidden="true" />
        Halted
      </Pill>
    );
  }
  if (on) {
    return (
      <Pill tone="ok">
        <Droplets className="h-3 w-3" aria-hidden="true" />
        Pump ON
      </Pill>
    );
  }
  return <Pill tone="neutral">Pump OFF</Pill>;
}

export function GrowLightBadge({ on }: { on: boolean | undefined }) {
  if (on) {
    return (
      <Pill tone="warn">
        <Sun className="h-3 w-3" aria-hidden="true" />
        Light ON
      </Pill>
    );
  }
  return <Pill tone="neutral">Light OFF</Pill>;
}

export function SeverityBadge({ severity }: { severity: AlertSeverity }) {
  if (severity === "critical") {
    return <Pill tone="danger">Critical</Pill>;
  }
  if (severity === "warning") {
    return <Pill tone="warn">Warning</Pill>;
  }
  return <Pill tone="info">Info</Pill>;
}

export function CommandStatusBadge({ status }: { status: CommandStatus }) {
  switch (status) {
    case "applied":
      return (
        <Pill tone="ok">
          <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
          Applied
        </Pill>
      );
    case "pending":
      return (
        <Pill tone="info">
          <Clock className="h-3 w-3" aria-hidden="true" />
          Pending
        </Pill>
      );
    case "rejected":
      return (
        <Pill tone="warn">
          <AlertTriangle className="h-3 w-3" aria-hidden="true" />
          Rejected
        </Pill>
      );
    case "expired":
      return (
        <Pill tone="danger">
          <Clock className="h-3 w-3" aria-hidden="true" />
          Expired
        </Pill>
      );
    case "failed":
      return (
        <Pill tone="danger">
          <XCircle className="h-3 w-3" aria-hidden="true" />
          Failed
        </Pill>
      );
  }
}
