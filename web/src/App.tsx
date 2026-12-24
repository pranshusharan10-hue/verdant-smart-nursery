import { useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, Clock, X, XCircle } from "lucide-react";
import type { NavPage } from "./types";
import { useNurseryStore } from "./useNurseryStore";
import { Sidebar, NAV_ITEMS } from "./components/Sidebar";
import { TopBar } from "./components/TopBar";
import { OverviewPage } from "./pages/OverviewPage";
import { ZonesPage } from "./pages/ZonesPage";
import { AnalyticsPage } from "./pages/AnalyticsPage";
import { AutomationPage } from "./pages/AutomationPage";
import { AlertsPage } from "./pages/AlertsPage";
import { SimulationLabPage } from "./pages/SimulationLabPage";

function initialPageFromHash(): NavPage {
  const hash = window.location.hash.replace(/^#\/?/, "");
  return NAV_ITEMS.some((i) => i.id === hash) ? (hash as NavPage) : "overview";
}

export default function App() {
  const store = useNurseryStore();
  const [activePage, setActivePage] = useState<NavPage>(initialPageFromHash);
  const [selectedZoneName, setSelectedZoneName] = useState<string>("tomato");
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  useEffect(() => {
    window.location.hash = activePage;
  }, [activePage]);

  useEffect(() => {
    const onHashChange = () => setActivePage(initialPageFromHash());
    window.addEventListener("hashchange", onHashChange);
    return () => window.removeEventListener("hashchange", onHashChange);
  }, []);

  const handleSelectPage = (page: NavPage) => {
    setActivePage(page);
    if (store.feedback?.tone === "success") {
      store.clearFeedback();
    }
  };

  const selectedZone =
    store.zonesByName[selectedZoneName] ?? store.zones[0] ?? null;

  useEffect(() => {
    if (!store.zonesByName[selectedZoneName] && store.zones.length > 0) {
      setSelectedZoneName(store.zones[0].zone);
    }
  }, [store.zones, store.zonesByName, selectedZoneName]);

  const feedback = store.feedback;
  const feedbackStyle =
    feedback?.tone === "success"
      ? "border-[#C8DED1] bg-[#E5EFE9] text-[#143322]"
      : feedback?.tone === "warning"
        ? "border-[#F5D08A] bg-[#FEF3C7] text-[#92400E]"
        : feedback?.tone === "error"
          ? "border-[#F5B7B7] bg-[#FEE2E2] text-[#991B1B]"
          : "border-[#CBD5E1] bg-[#EEF2F6] text-[#334155]";

  const FeedbackIcon =
    feedback?.tone === "success"
      ? CheckCircle2
      : feedback?.tone === "warning"
        ? AlertTriangle
        : feedback?.tone === "error"
          ? XCircle
          : Clock;

  return (
    <div className="min-h-screen bg-[#F6F4EE] text-[#17281E]">
      <Sidebar
        activePage={activePage}
        onSelectPage={handleSelectPage}
        mobileOpen={mobileMenuOpen}
        onCloseMobile={() => setMobileMenuOpen(false)}
        activeAlertCount={store.activeAlertCount}
        wsState={store.wsState}
        mqttConnected={store.mqttConnected}
        totalRows={store.health?.total_rows ?? null}
      />

      <div className="flex min-h-screen flex-col lg:pl-60">
        <TopBar
          activePage={activePage}
          onOpenMobile={() => setMobileMenuOpen(true)}
          wsState={store.wsState}
          reconnectAttempt={store.reconnectAttempt}
          lastSyncedAt={store.lastSyncedAt}
          onReconnect={store.reconnect}
          onRefresh={store.retry}
          loading={store.loading}
        />

        <main className="mx-auto w-full max-w-[1440px] flex-1 p-4 sm:p-6">
          {store.error && (
            <div
              role="alert"
              className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#F5B7B7] bg-[#FEE2E2] px-4 py-3 text-sm text-[#991B1B]"
            >
              <span>Unable to reach nursery API: {store.error}</span>
              <button
                type="button"
                onClick={store.retry}
                className="rounded-lg border border-[#991B1B]/30 bg-white px-3 py-1 text-xs font-semibold text-[#991B1B] hover:bg-[#FEF2F2]"
              >
                Retry
              </button>
            </div>
          )}

          {store.mqttConnected === false && !store.error && (
            <div
              role="status"
              className="mb-4 rounded-xl border border-[#F5D08A] bg-[#FEF3C7] px-4 py-2.5 text-xs font-medium text-[#92400E]"
            >
              MQTT broker disconnected — commands are unavailable and live readings may pause until reconnection.
            </div>
          )}

          {feedback && (
            <div
              role="status"
              aria-live="polite"
              className={`mb-4 flex items-center justify-between gap-3 rounded-xl border px-4 py-2.5 text-xs font-medium ${feedbackStyle}`}
            >
              <span className="flex items-center gap-2 min-w-0">
                <FeedbackIcon className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span className="truncate">{feedback.message}</span>
              </span>
              <button
                type="button"
                onClick={store.clearFeedback}
                aria-label="Dismiss status message"
                className="rounded p-0.5 hover:bg-black/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1C462F]/40"
              >
                <X className="h-3.5 w-3.5" aria-hidden="true" />
              </button>
            </div>
          )}

          {store.loading && !selectedZone ? (
            <div className="space-y-4" aria-busy="true" aria-label="Loading nursery data">
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
                {[0, 1, 2, 3].map((i) => (
                  <div key={i} className="h-36 animate-pulse rounded-xl border border-[#E4DFD4] bg-white/70" />
                ))}
              </div>
              <div className="h-80 animate-pulse rounded-xl border border-[#E4DFD4] bg-white/70" />
            </div>
          ) : !selectedZone ? (
            <div className="rounded-xl border border-dashed border-[#D1C9BA] bg-white px-6 py-12 text-center">
              <h2 className="text-base font-semibold text-[#143322]">No zone telemetry available</h2>
              <p className="mt-1 text-sm text-[#6C7066]">
                Ensure the backend stack is running and publishing simulated MQTT readings.
              </p>
              <button
                type="button"
                onClick={store.retry}
                className="mt-4 rounded-lg bg-[#1C462F] px-4 py-2 text-xs font-semibold text-white hover:bg-[#143322]"
              >
                Retry connection
              </button>
            </div>
          ) : activePage === "overview" ? (
            <OverviewPage
              zones={store.zones}
              selectedZone={selectedZone}
              onSelectZone={setSelectedZoneName}
              readings={store.history[selectedZone.zone] ?? []}
              alerts={store.alerts}
              inFlightActions={store.inFlightActions}
              onSendCommand={store.sendCommand}
              onNavigate={handleSelectPage}
            />
          ) : activePage === "zones" ? (
            <ZonesPage
              zones={store.zones}
              selectedZone={selectedZone}
              onSelectZone={setSelectedZoneName}
              readings={store.history[selectedZone.zone] ?? []}
            />
          ) : activePage === "analytics" ? (
            <AnalyticsPage
              zones={store.zones}
              selectedZone={selectedZone}
              onSelectZone={setSelectedZoneName}
              liveReadings={store.history[selectedZone.zone] ?? []}
              loadZoneHistory={store.loadZoneHistory}
            />
          ) : activePage === "automation" ? (
            <AutomationPage
              zones={store.zones}
              selectedZone={selectedZone}
              onSelectZone={setSelectedZoneName}
              commands={store.commands}
              inFlightActions={store.inFlightActions}
              onSendCommand={store.sendCommand}
            />
          ) : activePage === "alerts" ? (
            <AlertsPage zones={store.zones} alerts={store.alerts} />
          ) : (
            <SimulationLabPage
              zones={store.zones}
              selectedZone={selectedZone}
              onSelectZone={setSelectedZoneName}
              alerts={store.alerts}
              commands={store.commands}
              demoStatus={store.demoStatus}
              mqttConnected={store.mqttConnected}
              inFlightActions={store.inFlightActions}
              onSendCommand={store.sendCommand}
              onStartDemo={store.startDemo}
              onRestoreDemo={store.restoreDemo}
            />
          )}
        </main>
      </div>
    </div>
  );
}
