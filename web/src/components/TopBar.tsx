import { Menu, RefreshCw, FlaskConical, Wifi, WifiOff } from "lucide-react";
import { formatUtcTime } from "../format";
import type { NavPage, WsConnectionState } from "../types";
import { NAV_ITEMS } from "./Sidebar";

interface TopBarProps {
  activePage: NavPage;
  onOpenMobile: () => void;
  wsState: WsConnectionState;
  reconnectAttempt: number;
  lastSyncedAt: string | null;
  onReconnect: () => void;
  onRefresh: () => void;
  loading: boolean;
}

export function TopBar({
  activePage,
  onOpenMobile,
  wsState,
  reconnectAttempt,
  lastSyncedAt,
  onReconnect,
  onRefresh,
  loading,
}: TopBarProps) {
  const current = NAV_ITEMS.find((i) => i.id === activePage) ?? NAV_ITEMS[0];

  const connLabel =
    wsState === "live"
      ? "Live"
      : wsState === "connecting"
        ? "Connecting"
        : wsState === "reconnecting"
          ? `Reconnecting (${reconnectAttempt})`
          : "Offline";

  const connClasses =
    wsState === "live"
      ? "bg-[#E5EFE9] text-[#143322] border-[#C8DED1]"
      : wsState === "connecting" || wsState === "reconnecting"
        ? "bg-[#FEF3C7] text-[#92400E] border-[#F5D08A]"
        : "bg-[#FEE2E2] text-[#991B1B] border-[#F5B7B7]";

  return (
    <header className="sticky top-0 z-20 flex h-14 items-center justify-between gap-3 border-b border-[#E4DFD4] bg-[#FBF9F5]/95 px-4 backdrop-blur-sm sm:px-6">
      <div className="flex items-center gap-3 min-w-0">
        <button
          type="button"
          onClick={onOpenMobile}
          aria-label="Open navigation menu"
          className="lg:hidden rounded-md p-1.5 text-[#17281E] hover:bg-[#EFEBE1] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1C462F]/40"
        >
          <Menu className="h-5 w-5" aria-hidden="true" />
        </button>
        <div className="min-w-0">
          <h1 className="text-base font-semibold tracking-tight text-[#143322] truncate">
            {current.label}
          </h1>
          <p className="hidden sm:block text-[11px] text-[#6C7066] truncate">
            {current.subtitle}
          </p>
        </div>
      </div>

      <div className="flex items-center gap-2 shrink-0">
        <span
          className="inline-flex items-center gap-1 rounded-full border border-[#D1C9BA] bg-[#EFEBE1] px-2.5 py-0.5 text-[11px] font-semibold tracking-wide text-[#4E4638]"
          title="Telemetry and actuators are software-simulated"
        >
          <FlaskConical className="h-3 w-3" aria-hidden="true" />
          SIMULATED
        </span>

        <button type="button" onClick={onReconnect} aria-label="Reconnect live stream"
          title="Reconnect live stream" className="rounded-full focus-visible:ring-2">
        <span
          role="status"
          aria-live="polite"
          className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${connClasses}`}
        >
          {wsState === "offline" ? (
            <WifiOff className="h-3 w-3" aria-hidden="true" />
          ) : (
            <Wifi className="h-3 w-3" aria-hidden="true" />
          )}
          <span className="tabular-nums">{connLabel}</span>
        </span>
        </button>

        <span className="hidden md:inline text-[11px] text-[#6C7066] tabular-nums pl-1">
          {lastSyncedAt ? formatUtcTime(lastSyncedAt) : "Not synced"}
        </span>

        <button
          type="button"
          onClick={onRefresh}
          disabled={loading}
          title="Refresh data from API"
          aria-label="Refresh data from API"
          className="inline-flex h-8 w-8 items-center justify-center rounded-md border border-[#E4DFD4] bg-white text-[#4E564F] hover:bg-[#F0EDE5] hover:text-[#17281E] disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1C462F]/40"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} aria-hidden="true" />
        </button>
      </div>
    </header>
  );
}
