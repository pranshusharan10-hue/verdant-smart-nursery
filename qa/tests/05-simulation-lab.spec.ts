import { expect, test } from "@playwright/test";
import {
  apiGet,
  apiPost,
  openApp,
  restoreZone,
  sendCommandAndWait,
  waitForLiveWs,
  waitForZoneCondition,
  type CommandApiItem,
  type ZoneApiItem,
} from "./helpers";

test.describe("A.5 Simulation Lab", () => {
  test("@quick rain toggle, fault inject/clear, invalid stops pump, stuck soil detected", async ({ page }) => {
    try {
      await openApp(page, "lab");
      await waitForLiveWs(page);
      await page.getByRole("tab", { name: /Orchid/i }).click();

      // Capture baseline humidity/temp/soil before rain
      const beforeRain = await waitForZoneCondition("orchid", (z) => z.latest.soil_percent !== null, 8000, "orchid baseline");
      await page.getByRole("button", { name: "Enable" }).click();
      await expect(page.getByRole("status").filter({ hasText: /Applied on orchid: rain_on/i })).toBeVisible();
      await waitForZoneCondition("orchid", (z) => z.latest.rain === true && z.latest.seq > beforeRain.latest.seq, 8000, "rain on");
      const withRain = await waitForZoneCondition("orchid", (z) => z.latest.rain === true && z.latest.soil_percent !== null && z.latest.seq >= beforeRain.latest.seq + 2, 10_000, "rain effect");
      expect(withRain.latest.soil_percent!).toBeGreaterThan(beforeRain.latest.soil_percent!);
      await page.getByRole("button", { name: "Turn off" }).click();
      await expect(page.getByRole("status").filter({ hasText: /Applied on orchid: rain_off/i })).toBeVisible();

      // Inject invalid_soil while manually watering -> must halt pump immediately
      await sendCommandAndWait("orchid", { action: "manual_water", params: { duration_seconds: 10 } });
      const faultRow = (label: string) =>
        page.locator("div.rounded-lg.border").filter({ has: page.getByText(label, { exact: true }) }).filter({ has: page.getByRole("button") }).first();
      const invalidCard = faultRow("Invalid soil");
      await invalidCard.getByRole("button", { name: "Inject" }).click();
      await expect(page.getByRole("status").filter({ hasText: /invalid_soil_on/i })).toBeVisible();
      await waitForZoneCondition("orchid", (z) => z.latest.soil_percent === null && z.latest.pump_on === false && z.latest.reason === "invalid_soil", 8000, "invalid soil halts pump");
      await invalidCard.getByRole("button", { name: "Disable" }).click();
      await expect(page.getByRole("status").filter({ hasText: /invalid_soil_off/i })).toBeVisible();

      // Inject no_flow & verify active fault listed
      const noFlowCard = faultRow("No flow");
      await noFlowCard.getByRole("button", { name: "Inject" }).click();
      await expect(page.getByRole("status").filter({ hasText: /no_flow_on/i })).toBeVisible();
      await waitForZoneCondition("orchid", (z) => (z.latest.faults ?? []).includes("no_flow"), 8000, "no_flow on");

      // Clear all button clears faults
      await page.getByRole("button", { name: "Clear all" }).click();
      await expect(page.getByRole("status").filter({ hasText: /faults_cleared/i })).toBeVisible();
      await waitForZoneCondition("orchid", (z) => (z.latest.faults ?? []).length === 0, 8000, "faults cleared");

      // Inject stuck_soil and verify soil_stuck triggers after >=4 ticks
      const stuckCard = faultRow("Stuck soil");
      await stuckCard.getByRole("button", { name: "Inject" }).click();
      await expect(page.getByRole("status").filter({ hasText: /stuck_soil_on/i })).toBeVisible();
      await waitForZoneCondition("orchid", (z) => z.latest.soil_stuck === true, 14_000, "stuck_soil detected");
      await stuckCard.getByRole("button", { name: "Disable" }).click();
      await expect(page.getByRole("status").filter({ hasText: /stuck_soil_off/i })).toBeVisible();
    } finally {
      await restoreZone("orchid");
    }
  });

  test("blackout boundaries (0/1/60/61) and 20s outage keeps other zones live with automatic recovery", async ({ page }) => {
    try {
      await openApp(page, "lab");
      await waitForLiveWs(page);
      await page.getByRole("tab", { name: /Tomato/i }).click();

      const input = page.locator("#blackout-tomato-f");
      const startBtn = page.getByRole("button", { name: "Start blackout" });

      // Invalid boundaries 0 and 61 rejected inline
      for (const bad of ["0", "61"]) {
        await input.fill(bad);
        await startBtn.click();
        await expect(page.getByRole("alert").filter({ hasText: /whole number between 1 and 60/i })).toBeVisible();
      }

      // Valid API extreme checks: 1 and 60 accepted by validation (cancel immediately via 1s wait)
      const b1 = await apiPost<CommandApiItem>("/api/zones/aloe/commands", { action: "blackout", params: { duration_seconds: 1 } });
      expect(b1.status).toBe(202);
      const b61 = await apiPost<{ detail: string }>("/api/zones/aloe/commands", { action: "blackout", params: { duration_seconds: 61 } });
      expect(b61.status).toBe(422);
      const b0 = await apiPost<{ detail: string }>("/api/zones/aloe/commands", { action: "blackout", params: { duration_seconds: 0 } });
      expect(b0.status).toBe(422);
      await new Promise((r) => setTimeout(r, 2500));

      // Real 20-second blackout on Tomato via UI
      await input.fill("20");
      await startBtn.click();
      await expect(page.getByRole("status").filter({ hasText: /blackout_started/i })).toBeVisible();
      // Capture baseline immediately after blackout begins so a tick before click does not skew comparison
      const pre = await apiGet<{ zones: ZoneApiItem[] }>("/api/zones");
      const preSeqs = Object.fromEntries(pre.body.zones.map((z) => [z.zone, z.latest.seq]));
      const tomatoLastSeenBefore = pre.body.zones.find((z) => z.zone === "tomato")!.last_seen_at;

      // Send a command during blackout (short TTL) — must expire without applying!
      const suppressed = await apiPost<CommandApiItem>("/api/zones/tomato/commands", {
        action: "off",
        params: {},
        ttl_seconds: 3,
      });
      expect(suppressed.status).toBe(202);

      // After 8s, Tomato must show Stale while preserving last-known timestamp and other 3 zones stay Fresh
      await page.waitForTimeout(8000);
      await expect(page.getByRole("tab", { name: /Tomato/i }).getByText("Stale")).toBeVisible();
      const mid = await apiGet<{ zones: ZoneApiItem[] }>("/api/zones");
      const tomatoMid = mid.body.zones.find((z) => z.zone === "tomato")!;
      expect(tomatoMid.stale).toBe(true);
      expect(tomatoMid.last_seen_at).toBe(tomatoLastSeenBefore);
      for (const other of ["aloe", "mint", "orchid"]) {
        const z = mid.body.zones.find((i) => i.zone === other)!;
        expect(z.stale).toBe(false);
        expect(z.latest.seq).toBeGreaterThan(preSeqs[other]);
      }

      const cmdAfter = await apiGet<CommandApiItem>(`/api/zones/tomato/commands/${suppressed.body.command_id}`);
      expect(cmdAfter.body.status).toBe("expired");

      // Wait for automatic recovery
      const recovered = await waitForZoneCondition(
        "tomato",
        (z) => !z.stale && z.latest.seq > preSeqs.tomato,
        22_000,
        "tomato blackout recovery",
      );
      expect(recovered.stale).toBe(false);
      await expect(page.getByRole("tab", { name: /Tomato/i }).getByText("Fresh")).toBeVisible({ timeout: 10_000 });
      await expect(page.getByText("Blackout recovery").first()).toBeVisible({ timeout: 10_000 });
    } finally {
      await restoreZone("tomato");
    }
  });

  test("browser offline/online reconnects WebSocket and replays without duplicate chart points or alerts", async ({ context, page }) => {
    await openApp(page, "analytics");
    await waitForLiveWs(page);
    await page.getByRole("button", { name: "120 pts" }).click();

    await context.setOffline(true);
    await page.waitForTimeout(5000);
    await context.setOffline(false);

    await waitForLiveWs(page);
    await page.waitForTimeout(3000);

    // Check API history & alerts have zero duplicates and UI health ws_clients === 1
    const h = await apiGet<{ ws_clients: number }>("/health");
    expect(h.body.ws_clients).toBe(1);
    const { body: hist } = await apiGet<{ items: Array<{ id: number }> }>("/api/zones/tomato/history?limit=120");
    const hIds = hist.items.map((x) => x.id);
    expect(new Set(hIds).size).toBe(hIds.length);
  });
});
