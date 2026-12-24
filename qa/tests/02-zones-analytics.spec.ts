import { expect, test } from "@playwright/test";
import {
  apiGet,
  clickNav,
  openApp,
  restoreZone,
  sendCommandAndWait,
  waitForLiveWs,
  waitForZoneCondition,
} from "./helpers";

interface HistoryItem {
  id: number;
  seq: number;
  timestamp: string;
  soil_percent: number | null;
  temperature_c: number;
  humidity_percent: number;
  ldr_raw: number;
  mq135_raw: number;
  pump_on: boolean;
  reason: string;
}

test.describe("A.2 Zones and Analytics", () => {
  test("@quick Zones page shows 15 rows descending in UTC with thresholds and reasons", async ({ page }) => {
    await openApp(page, "zones");
    await waitForLiveWs(page);

    const rows = page.locator("table tbody tr");
    await expect(rows.first()).toBeVisible();
    const count = await rows.count();
    expect(count).toBeGreaterThan(0);
    expect(count).toBeLessThanOrEqual(15);

    const seqs: number[] = [];
    for (let i = 0; i < count; i++) {
      const cells = rows.nth(i).locator("td");
      const seqText = await cells.nth(0).innerText();
      const tsText = await cells.nth(1).innerText();
      expect(tsText).toMatch(/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} UTC$/);
      seqs.push(Number(seqText.replace("#", "")));
    }
    for (let i = 1; i < seqs.length; i++) {
      expect(seqs[i]).toBeLessThanOrEqual(seqs[i - 1]);
    }

    await expect(page.getByText(/sim-tomato/)).toBeVisible();
    await expect(page.locator("dt").getByText("Thresholds", { exact: true })).toBeVisible();
    await expect(page.locator("dt").getByText("Pump reason", { exact: true })).toBeVisible();
  });

  test("@quick Analytics window toggles, Reload, recomputed averages and tooltips", async ({ page }) => {
    await openApp(page, "analytics");
    await waitForLiveWs(page);

    for (const opt of [60, 120, 240, 480]) {
      await page.getByRole("button", { name: `${opt} pts` }).click();
      await expect(page.getByText(new RegExp(`Showing \\d+ readings`))).toBeVisible();
    }

    await page.getByRole("button", { name: "Reload" }).click();
    await page.waitForTimeout(500);

    // Independently recompute averages from matching /api/zones/tomato/history?limit=480
    const { body } = await apiGet<{ items: HistoryItem[] }>("/api/zones/tomato/history?limit=480");
    expect(body.items.length).toBeGreaterThan(0);
    const validSoil = body.items.filter((r) => r.soil_percent !== null).map((r) => r.soil_percent as number);
    const avgSoil = validSoil.reduce((a, b) => a + b, 0) / validSoil.length;
    const avgTemp = body.items.reduce((a, r) => a + r.temperature_c, 0) / body.items.length;
    const avgHum = body.items.reduce((a, r) => a + r.humidity_percent, 0) / body.items.length;
    const duty = (body.items.filter((r) => r.pump_on).length / body.items.length) * 100;

    // Reload UI at 480 pts right after API sample and check within modest rounding tolerance
    const readKpi = async (label: string) => {
      const card = page.locator("div").filter({ hasText: new RegExp(`^${label}`) }).first();
      const txt = await card.innerText();
      return parseFloat(txt.replace(/[^0-9.-]/g, ""));
    };
    const uiSoil = await readKpi("Avg soil moisture");
    const uiTemp = await readKpi("Avg temperature");
    const uiHum = await readKpi("Avg humidity");
    const uiDuty = await readKpi("Pump duty cycle");

    if (validSoil.length > 0) expect(Math.abs(uiSoil - avgSoil)).toBeLessThan(1.5);
    expect(Math.abs(uiTemp - avgTemp)).toBeLessThan(1.0);
    expect(Math.abs(uiHum - avgHum)).toBeLessThan(2.0);
    expect(Math.abs(uiDuty - duty)).toBeLessThan(4.0);

    // Hover chart tooltip
    const chartBox = await page.locator(".recharts-responsive-container").first().boundingBox();
    expect(chartBox).not.toBeNull();
    await page.mouse.move(chartBox!.x + chartBox!.width * 0.5, chartBox!.y + chartBox!.height * 0.5);
    await expect(page.locator(".recharts-tooltip-wrapper").first()).toBeVisible();

    // Verify bounded live window <= 120 pts
    await page.getByRole("button", { name: "120 pts" }).click();
    const banner = await page.getByText(/Showing \d+ readings/).innerText();
    const shown = Number(banner.match(/Showing (\d+)/)?.[1] ?? "999");
    expect(shown).toBeLessThanOrEqual(120);
  });

  test("invalid soil reading displays Invalid/gap (never 0%)", async ({ page }) => {
    try {
      await sendCommandAndWait("orchid", { action: "set_fault", params: { fault: "invalid_soil", enabled: true } });
      await waitForZoneCondition("orchid", (z) => z.latest.soil_percent === null && z.latest.reason === "invalid_soil", 10_000, "invalid soil");

      await openApp(page, "zones");
      await waitForLiveWs(page);
      await page.getByRole("tab", { name: /Orchid/i }).click();
      await expect(page.locator("dl").getByText("Invalid", { exact: true }).first()).toBeVisible();
      await expect(page.locator("table tbody tr").first().getByRole("cell", { name: "Invalid", exact: true })).toBeVisible();

      await clickNav(page, "Overview");
      await expect(page.getByText("Soil sensor fault").first()).toBeVisible();
    } finally {
      await restoreZone("orchid");
    }
  });

  test("[synthetic] delayed history response does not overwrite newly selected zone", async ({ page }) => {
    await page.route("**/api/zones/tomato/history?limit=480", async (route) => {
      await new Promise((r) => setTimeout(r, 1500));
      await route.continue();
    });

    await openApp(page, "analytics");
    await waitForLiveWs(page);
    await page.getByRole("button", { name: "480 pts" }).click();
    // Switch immediately to Aloe while Tomato 480-pt fetch is still delayed
    await page.getByRole("tab", { name: /Aloe/i }).click();
    await page.waitForTimeout(2200);

    // Selected banner & chart must stay Aloe (not overwritten by Tomato!)
    const summaryText = await page.getByText(/Showing \d+ readings/).innerText();
    expect(summaryText).toContain("Aloe");
    const aloeApi = await apiGet<{ items: HistoryItem[] }>("/api/zones/aloe/history?limit=480");
    const tomatoApi = await apiGet<{ items: HistoryItem[] }>("/api/zones/tomato/history?limit=480");
    // Also check avg soil matches Aloe rather than Tomato when their averages differ
    const aloeSoil = aloeApi.body.items.filter((i) => i.soil_percent !== null).map((i) => i.soil_percent as number);
    const tomatoSoil = tomatoApi.body.items.filter((i) => i.soil_percent !== null).map((i) => i.soil_percent as number);
    if (aloeSoil.length > 0 && tomatoSoil.length > 0) {
      const aAvg = aloeSoil.reduce((a, b) => a + b, 0) / aloeSoil.length;
      const tAvg = tomatoSoil.reduce((a, b) => a + b, 0) / tomatoSoil.length;
      if (Math.abs(aAvg - tAvg) > 3) {
        const uiAvg = parseFloat(
          (await page.locator("div").filter({ hasText: /^Avg soil moisture/ }).first().innerText()).replace(/[^0-9.-]/g, ""),
        );
        expect(Math.abs(uiAvg - aAvg)).toBeLessThan(Math.abs(uiAvg - tAvg));
      }
    }
    await page.unroute("**/api/zones/tomato/history?limit=480");

    // Delayed error response from old zone must not show error banner or spinner on newly selected zone
    await page.route("**/api/zones/tomato/history?limit=480", async (route) => {
      await new Promise((r) => setTimeout(r, 1200));
      await route.fulfill({
        status: 500,
        contentType: "application/json",
        body: JSON.stringify({ detail: "stale error should be ignored" }),
      });
    });
    await page.getByRole("tab", { name: /Tomato/i }).click();
    await page.getByRole("tab", { name: /Aloe/i }).click();
    await page.waitForTimeout(1600);
    await expect(page.getByRole("alert").filter({ hasText: /stale error/i })).toBeHidden();
    await expect(page.getByText(/Showing \d+ readings/)).toContainText("Aloe");
    await page.unroute("**/api/zones/tomato/history?limit=480");
  });

  test("irrigation usage and baseline comparison controls work with disclaimer", async ({ page }) => {
    await openApp(page, "analytics");
    await waitForLiveWs(page);
    const section = page.getByRole("region", { name: "Irrigation usage and baseline comparison" });
    await expect(section).toBeVisible();
    await expect(section.getByText(/no real-world water-saving claims/i)).toBeVisible();
    await expect(section.getByRole("cell", { name: /Tomato/i })).toBeVisible();

    await section.locator("#cmp-ticks").selectOption("576");
    await section.locator("#cmp-schedule").selectOption("24-3");
    await section.locator("#cmp-flow").fill("0.5");
    await section.locator("#cmp-rain").fill("0.1");
    await section.getByRole("button", { name: "Compare" }).click();
    await expect(section.getByText("No real-world water-saving claims.", { exact: false })).toBeVisible();

    // Invalid flow boundary leaves table intact and displays inline error
    await section.locator("#cmp-flow").fill("0");
    await section.getByRole("button", { name: "Compare" }).click();
    await expect(section.getByRole("alert").filter({ hasText: /between 0\.01 and 10/i })).toBeVisible();
  });
});
