import { expect, test } from "@playwright/test";
import {
  apiGet,
  attachErrorCollectors,
  clickNav,
  openApp,
  waitForLiveWs,
  type ZoneApiItem,
} from "./helpers";

test.describe("A.1 Global and Overview", () => {
  test("@quick navigates all six pages, in-page links, refresh preserves route", async ({ page }) => {
    const errors = attachErrorCollectors(page);
    await openApp(page, "overview");
    await waitForLiveWs(page);

    for (const [label, hash, heading] of [
      ["Zones", "#zones", /Bay/i],
      ["Analytics", "#analytics", /Temperature and humidity/i],
      ["Automation", "#automation", /Interlocks & lighting schedule/i],
      ["Alerts", "#alerts", /Alert history/i],
      ["Simulation Lab", "#lab", /Software simulation sandbox/i],
      ["Overview", "#overview", /soil moisture/i],
    ] as const) {
      await clickNav(page, label);
      await expect(page).toHaveURL(new RegExp(`${hash}$`));
      await expect(page.getByText(heading).first()).toBeVisible();
    }

    await page.getByRole("button", { name: "View all alerts" }).click();
    await expect(page).toHaveURL(/#alerts$/);
    await page.reload();
    await expect(page).toHaveURL(/#alerts$/);
    await expect(page.getByText("Alert history")).toBeVisible();

    await clickNav(page, "Overview");
    await page.getByRole("button", { name: "Open lab" }).click();
    await expect(page).toHaveURL(/#lab$/);

    expect(errors.consoleErrors).toEqual([]);
    expect(errors.pageErrors).toEqual([]);
    expect(errors.failedRequests).toEqual([]);
  });

  test("@quick keyboard zone switching, rapid switching, and reload without cross-zone bleed", async ({ page }) => {
    await openApp(page, "overview");
    await waitForLiveWs(page);

    const tomatoTab = page.getByRole("tab", { name: /Tomato/i });
    await tomatoTab.focus();
    await page.keyboard.press("ArrowRight");
    await expect(page.getByRole("tab", { name: /Aloe/i })).toHaveAttribute("aria-selected", "true");
    await expect(page.getByRole("heading", { name: "Aloe soil moisture" })).toBeVisible();

    await page.keyboard.press("End");
    await expect(page.getByRole("tab", { name: /Orchid/i })).toHaveAttribute("aria-selected", "true");
    await page.keyboard.press("Home");
    await expect(page.getByRole("tab", { name: /Tomato/i })).toHaveAttribute("aria-selected", "true");

    // Rapid switch sequence
    for (const z of ["Aloe", "Mint", "Orchid", "Tomato", "Mint", "Aloe"]) {
      await page.getByRole("tab", { name: new RegExp(z, "i") }).click();
    }
    await expect(page.getByRole("heading", { name: "Aloe soil moisture" })).toBeVisible();
    await expect(page.getByText("Mode (Aloe)")).toBeVisible();

    // Wait up to 5s to distinguish brief TCP close lag from a leaked WS connection
    let wsClients = -1;
    const deadline = Date.now() + 5000;
    while (Date.now() < deadline) {
      const health = await apiGet<{ ws_clients: number }>("/health");
      wsClients = health.body.ws_clients;
      if (wsClients === 1) break;
      await page.waitForTimeout(500);
    }
    expect(wsClients, "Expected exactly 1 WS client after rapid zone switching").toBe(1);

    await page.reload();
    await waitForLiveWs(page);
    await expect(page.getByRole("heading", { name: "Tomato soil moisture" })).toBeVisible();
    let wsClientsAfter = -1;
    const deadline2 = Date.now() + 5000;
    while (Date.now() < deadline2) {
      const healthAfter = await apiGet<{ ws_clients: number }>("/health");
      wsClientsAfter = healthAfter.body.ws_clients;
      if (wsClientsAfter === 1) break;
      await page.waitForTimeout(500);
    }
    expect(wsClientsAfter, "Expected exactly 1 WS client after reload").toBe(1);
  });

  test("@quick observes 10s of live updates matching API snapshots", async ({ page }) => {
    await openApp(page, "overview");
    await waitForLiveWs(page);

    const seqLocator = page.locator("div").filter({ hasText: /^Latest reading/ }).first();
    const initialText = await seqLocator.innerText();
    const initialMatch = initialText.match(/#(\d+)/);
    expect(initialMatch).not.toBeNull();
    const initialSeq = Number(initialMatch![1]);

    await page.waitForTimeout(10_500);

    const afterText = await seqLocator.innerText();
    const afterMatch = afterText.match(/#(\d+)/);
    expect(afterMatch).not.toBeNull();
    const afterSeq = Number(afterMatch![1]);
    expect(afterSeq).toBeGreaterThan(initialSeq + 2);

    const apiZones = await apiGet<{ zones: ZoneApiItem[] }>("/api/zones");
    const tomato = apiZones.body.zones.find((z) => z.zone === "tomato")!;
    expect(Math.abs(tomato.latest.seq - afterSeq)).toBeLessThanOrEqual(2);

    const activePumpsApi = apiZones.body.zones.filter((z) => z.latest.pump_on).length;
    const pumpCard = page.locator("div").filter({ hasText: /^Pumps running/ }).first();
    const uiPumps = Number((await pumpCard.innerText()).match(/\n(\d+)/)?.[1] ?? "-1");
    expect(uiPumps).toBeGreaterThanOrEqual(0);
    expect(Math.abs(uiPumps - activePumpsApi)).toBeLessThanOrEqual(4);

    // Refresh icon button triggers real reload cleanly
    await page.getByRole("button", { name: "Refresh data from API" }).click();
    await expect(page.getByRole("heading", { name: "Tomato soil moisture" })).toBeVisible();
  });

  test("[synthetic] loading, empty, slow, and unavailable API states", async ({ page }) => {
    // 1. Loading & slow API (delay both REST and WS so initial loading skeleton is actually reachable)
    await page.route("**/api/zones", async (route) => {
      await new Promise((r) => setTimeout(r, 1500));
      await route.continue();
    });
    await page.routeWebSocket("**/ws**", async (ws) => {
      await new Promise((r) => setTimeout(r, 1500));
      ws.close();
    });
    await page.goto("/#overview");
    await expect(page.locator("[aria-busy='true']")).toBeVisible();
    await expect(page.getByRole("tab", { name: /Tomato/i })).toBeVisible({ timeout: 10_000 });
    await page.unrouteAll({ behavior: "ignoreErrors" });

    // 2. Empty state when /api/zones returns zero zones and /ws returns empty snapshot
    await page.route("**/api/zones", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ source: "simulated", stale_after_seconds: 6, count: 0, zones: [] }),
      }),
    );
    await page.routeWebSocket("**/ws**", (ws) => {
      ws.send(JSON.stringify({
        type: "snapshot",
        data: { source: "simulated", mqtt_connected: true, stale_after_seconds: 6, latest_telemetry_id: 0, latest_alert_id: 0, zones: [] },
      }));
    });
    await page.reload();
    await expect(page.getByText("No zone telemetry available")).toBeVisible();
    const retryEmptyBtn = page.getByRole("button", { name: "Retry connection" });
    await expect(retryEmptyBtn).toBeVisible();
    await page.unroute("**/api/zones");
    await retryEmptyBtn.click();
    await expect(page.getByRole("tab", { name: /Tomato/i })).toBeVisible({ timeout: 10_000 });
    await page.unrouteAll({ behavior: "ignoreErrors" });

    // 3. Unavailable API (503) + recovery via Retry
    let fail = true;
    await page.route("**/api/zones", (route) => {
      if (fail) {
        return route.fulfill({
          status: 503,
          contentType: "application/json",
          body: JSON.stringify({ detail: "database unavailable" }),
        });
      }
      return route.continue();
    });
    await page.routeWebSocket("**/ws**", (ws) => {
      ws.close();
    });
    await page.reload();
    await expect(page.getByRole("alert").filter({ hasText: /database unavailable/i })).toBeVisible();
    fail = false;
    await page.getByRole("button", { name: "Retry", exact: true }).click();
    await expect(page.getByRole("tab", { name: /Tomato/i })).toBeVisible({ timeout: 10_000 });
  });
});
