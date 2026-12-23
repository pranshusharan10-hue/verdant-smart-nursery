import { useEffect } from "react";
import {
  Bell,
  FlaskConical,
  LayoutDashboard,
  LineChart,
  SlidersHorizontal,
  Sprout,
  X,
} from "lucide-react";
import type { NavPage, WsConnectionState } from "../types";

export const NAV_ITEMS: Array<{
  id: NavPage;
  label: string;
  subtitle: string;
  icon: typeof LayoutDashboard;
}> = [
  { id: "overview", label: "Overview", subtitle: "Live nursery status and selected zone controls", icon: LayoutDashboard },
  { id: "zones", label: "Zones", subtitle: "Inspect per-zone readings, thresholds, and history", icon: Sprout },
  { id: "analytics", label: "Analytics", subtitle: "Bounded sensor trends and environmental baselines", icon: LineChart },
  { id: "automation", label: "Automation", subtitle: "Pump modes, watering limits, and hysteresis bands", icon: SlidersHorizontal },
  { id: "alerts", label: "Alerts", subtitle: "Active warnings and persisted state transitions", icon: Bell },
  { id: "lab", label: "Simulation Lab", subtitle: "Controlled fault injection and blackout recovery tests", icon: FlaskConical },
];

interface SidebarProps {
  activePage: NavPage;
  onSelectPage: (page: NavPage) => void;
  mobileOpen: boolean;
  onCloseMobile: () => void;
  activeAlertCount: number;
  wsState: WsConnectionState;
  mqttConnected: boolean | null;
  totalRows: number | null;
}

export function Sidebar({
  activePage,
  onSelectPage,
  mobileOpen,
  onCloseMobile,
  activeAlertCount,
  wsState,
  mqttConnected,
  totalRows,
}: SidebarProps) {
  useEffect(() => {
    if (!mobileOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onCloseMobile();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [mobileOpen, onCloseMobile]);

  const navContent = (
    <div className="flex h-full flex-col bg-[#FBF9F5] border-r border-[#E4DFD4]">
      <div className="flex h-14 items-center justify-between px-4 border-b border-[#E4DFD4]">
        <div className="flex items-center gap-2.5 min-w-0">
          <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-[#1C462F] text-[#F6F4EE]">
            <Sprout className="h-4 w-4" strokeWidth={2} aria-hidden="true" />
          </div>
          <div className="min-w-0 leading-tight">
            <div className="text-sm font-semibold tracking-tight text-[#143322] truncate">
              Verdant
            </div>
            <div className="text-[11px] font-medium text-[#6C7066] truncate">
              Smart Nursery
            </div>
          </div>
        </div>
        <button
          type="button"
          onClick={onCloseMobile}
          aria-label="Close navigation menu"
          className="lg:hidden rounded-md p-1.5 text-[#4E564F] hover:bg-[#EFEBE1] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1C462F]/40"
        >
          <X className="h-4 w-4" aria-hidden="true" />
        </button>
      </div>

      <nav aria-label="Primary navigation" className="flex-1 overflow-y-auto px-3 py-4">
        <div className="px-2 pb-2 text-[10px] font-semibold uppercase tracking-[0.08em] text-[#6C7066]">
          Console
        </div>
        <ul className="space-y-1">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = activePage === item.id;
            return (
              <li key={item.id}>
                <button
                  type="button"
                  onClick={() => {
                    onSelectPage(item.id);
                    onCloseMobile();
                  }}
                  aria-current={active ? "page" : undefined}
                  className={[
                    "flex w-full items-center justify-between rounded-lg px-2.5 py-2 text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1C462F]/40",
                    active
                      ? "bg-[#E5EFE9] text-[#143322]"
                      : "text-[#4E564F] hover:bg-[#F0EDE5] hover:text-[#17281E]",
                  ].join(" ")}
                >
                  <span className="flex items-center gap-2.5 min-w-0">
                    <Icon
                      className={active ? "h-4 w-4 shrink-0 text-[#1C462F]" : "h-4 w-4 shrink-0 text-[#6C7066]"}
                      strokeWidth={active ? 2.1 : 1.75}
                      aria-hidden="true"
                    />
                    <span className="truncate">{item.label}</span>
                  </span>
                  {item.id === "alerts" && activeAlertCount > 0 && (
                    <span className="ml-2 inline-flex min-w-[20px] items-center justify-center rounded-full bg-[#FEF3C7] px-1.5 py-0.5 text-[11px] font-semibold text-[#92400E] border border-[#F5D08A] tabular-nums">
                      {activeAlertCount}
                    </span>
                  )}
                </button>
              </li>
            );
          })}
        </ul>
      </nav>

      <div className="border-t border-[#E4DFD4] px-4 py-3.5 text-xs">
        <div className="flex items-center justify-between py-0.5">
          <span className="text-[#6C7066]">Stream</span>
          <span className="font-medium text-[#17281E] capitalize">{wsState}</span>
        </div>
        <div className="flex items-center justify-between py-0.5">
          <span className="text-[#6C7066]">MQTT Broker</span>
          <span
            className={
              mqttConnected === true
                ? "font-medium text-[#1C462F]"
                : mqttConnected === false
                  ? "font-medium text-[#991B1B]"
                  : "font-medium text-[#6C7066]"
            }
          >
            {mqttConnected === true ? "Connected" : mqttConnected === false ? "Disconnected" : "Unknown"}
          </span>
        </div>
        <div className="flex items-center justify-between py-0.5">
          <span className="text-[#6C7066]">Readings stored</span>
          <span className="font-medium text-[#17281E] tabular-nums">
            {totalRows !== null ? totalRows.toLocaleString() : "—"}
          </span>
        </div>
        <p className="mt-2 pt-2 border-t border-[#E4DFD4] text-[11px] leading-snug text-[#6C7066]">
          All sensors and actuators are software-simulated for local demonstration.
        </p>
      </div>
    </div>
  );

  return (
    <>
      <aside className="hidden lg:fixed lg:inset-y-0 lg:left-0 lg:z-30 lg:block lg:w-60">
        {navContent}
      </aside>

      {mobileOpen && (
        <div className="fixed inset-0 z-50 lg:hidden" role="dialog" aria-modal="true" aria-label="Navigation menu">
          <button
            type="button"
            aria-label="Close navigation backdrop"
            onClick={onCloseMobile}
            className="fixed inset-0 bg-[#143322]/25"
          />
          <aside className="relative z-10 h-full w-64 max-w-[82vw] shadow-lg">
            {navContent}
          </aside>
        </div>
      )}
    </>
  );
}
