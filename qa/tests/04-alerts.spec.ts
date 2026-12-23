import { expect, test } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { apiGet, openApp, qaPsql, waitForLiveWs, type ZoneApiItem } from "./helpers";

interface AlertItem {
  id: number;
  zone: string;
  alert_type: string;
  severity: string;
  state: string;
  message: string;
  recorded_at: string;
}

test.describe("A.4 Alerts", () => {
  test("@quick zone/type filters, active-only, combined filters, empty state, and backend parity", async ({ page }) => {
    await openApp(page, "alerts");
    await waitForLiveWs(page);

    // Compare active count displayed on Alerts page vs API /api/zones + stale
    const { body: zonesBody } = await apiGet<{ zones: ZoneApiItem[] }>("/api/zones");
    const backendActive = zonesBody.zones.reduce((acc, z) => {
      const types = new Set(z.active_alerts.map((a) => a.alert_type));
      if (z.stale) types.add("stale");
      return acc + types.size;
    }, 0);
    const activeHeading = await page.getByText(/^\d+ active$/).innerText();
    const uiActive = Number(activeHeading.match(/^(\d+)/)?.[1] ?? "-1");
    expect(Math.abs(uiActive - backendActive)).toBeLessThanOrEqual(2);

    // Exercise every zone option
    const zoneSelect = page.locator("#alert-zone-filter");
    for (const opt of ["tomato", "aloe", "mint", "orchid", "all"]) {
      await zoneSelect.selectOption(opt);
      await expect(page.getByText(/Showing \d+ of \d+ stored events/)).toBeVisible();
    }

    // Exercise every dynamic alert type option
    const typeSelect = page.locator("#alert-type-filter");
    const typeValues = await typeSelect.locator("option").evaluateAll((els) =>
      els.map((el) => (el as HTMLOptionElement).value),
    );
    expect(typeValues).toContain("all");
    for (const val of typeValues) {
      await typeSelect.selectOption(val);
      await expect(page.getByText(/Showing \d+ of \d+ stored events/)).toBeVisible();
    }

    // Combined filter + Active entries only
    await zoneSelect.selectOption("tomato");
    await typeSelect.selectOption("all");
    const activeCb = page.getByLabel("Active entries only");
    await activeCb.check();
    await expect(page.getByText(/Showing \d+ of \d+ stored events/)).toBeVisible();

    // Guaranteed empty result using a type unlikely/absent or combined with a zone lacking motion/active
    if (typeValues.includes("motion")) {
      await typeSelect.selectOption("motion");
      await expect(page.getByText("No alert events match the current filters.")).toBeVisible();
    }
    await activeCb.uncheck();
    await zoneSelect.selectOption("all");
    await typeSelect.selectOption("all");
  });

  test("measures alert churn, MQ-135 short cycles, duplicates, and stored-vs-loaded label accuracy", async ({ page }) => {
    await openApp(page, "alerts");
    await waitForLiveWs(page);

    // Wait briefly so any initial simulated alerts accumulate
    const { body: alertsRes } = await apiGet<{ count: number; items: AlertItem[] }>("/api/alerts?limit=500");
    const ids = alertsRes.items.map((a) => a.id);
    const uniqueIds = new Set(ids);
    expect(uniqueIds.size).toBe(ids.length); // No duplicate event IDs

    const totalDbAlerts = Number(qaPsql("SELECT COUNT(*) FROM alert_events;"));
    const dupTelemetry = Number(
      qaPsql(
        "SELECT COUNT(*) FROM (SELECT device_id, boot_id, seq FROM telemetry GROUP BY device_id, boot_id, seq HAVING COUNT(*) > 1) d;",
      ),
    );
    const sameStateConsecutive = Number(
      qaPsql(
        "WITH ordered AS (SELECT id, zone, alert_type, state, LAG(state) OVER (PARTITION BY zone, alert_type ORDER BY id) prev_state FROM alert_events WHERE state IN ('active','cleared')) SELECT COUNT(*) FROM ordered WHERE state = prev_state;",
      ),
    );
    const mq135Raw = qaPsql(
      "WITH paired AS (SELECT zone, state, recorded_at, LAG(state) OVER (PARTITION BY zone ORDER BY id) AS prev_state, LAG(recorded_at) OVER (PARTITION BY zone ORDER BY id) AS prev_at FROM alert_events WHERE alert_type='mq135_trend') SELECT COALESCE(json_agg(t), '[]'::json) FROM (SELECT zone, COUNT(*) AS clear_cycles, ROUND(MIN(EXTRACT(EPOCH FROM (recorded_at - prev_at)))::numeric, 2) AS min_sec, ROUND(MAX(EXTRACT(EPOCH FROM (recorded_at - prev_at)))::numeric, 2) AS max_sec, COUNT(*) FILTER (WHERE EXTRACT(EPOCH FROM (recorded_at - prev_at)) <= 4.5) AS cycles_le_4_5s FROM paired WHERE state='cleared' AND prev_state='active' GROUP BY zone ORDER BY zone) t;",
    );
    const byTypeRaw = qaPsql(
      "SELECT COALESCE(json_agg(t), '[]'::json) FROM (SELECT alert_type, state, COUNT(*) AS count FROM alert_events GROUP BY alert_type, state ORDER BY alert_type, state) t;",
    );

    const summaryText = await page.getByText(/Showing \d+ of \d+ stored events/).innerText();
    const displayedTotal = Number(summaryText.match(/of (\d+) stored events/)?.[1] ?? "-1");

    const metrics = {
      captured_at: new Date().toISOString(),
      total_db_alerts: totalDbAlerts,
      displayed_total_in_ui: displayedTotal,
      api_limit_500_count: alertsRes.count,
      duplicate_alert_ids: ids.length - uniqueIds.size,
      duplicate_telemetry_keys: dupTelemetry,
      same_state_consecutive_transitions: sameStateConsecutive,
      by_type: JSON.parse(byTypeRaw),
      mq135_cycles: JSON.parse(mq135Raw),
    };

    fs.mkdirSync(path.join(process.cwd(), "artifacts"), { recursive: true });
    fs.writeFileSync(path.join(process.cwd(), "artifacts", "alert-metrics.json"), JSON.stringify(metrics, null, 2));

    expect(dupTelemetry).toBe(0);
    expect(sameStateConsecutive).toBe(0);

    // Note: intentionally check exact label parity so a mismatch between loaded buffer (<=200)
    // and total stored DB events is honestly surfaced if totalDbAlerts > 150.
    if (totalDbAlerts > 150) {
      expect(displayedTotal, "Alerts UI labels loaded buffer size as 'stored events'").toBe(totalDbAlerts);
    }
  });
});
