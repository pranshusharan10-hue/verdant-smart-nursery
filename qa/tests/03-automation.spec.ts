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
} from "./helpers";

test.describe("A.3 Automation", () => {
  test("@quick Auto, Pump off, manual water, thresholds, reset persist after reload", async ({ page }) => {
    try {
      await openApp(page, "automation");
      await waitForLiveWs(page);
      await page.getByRole("tab", { name: /Mint/i }).click();

      // Pump off
      await page.getByRole("button", { name: "Pump off" }).click();
      await expect(page.getByRole("status").filter({ hasText: /Applied on mint: mode_off/i })).toBeVisible();
      await waitForZoneCondition("mint", (z) => z.latest.mode === "off" && !z.latest.pump_on, 8000, "mint off");

      // Bounded manual watering (4s)
      const dur = page.locator("#water-dur-mint");
      await dur.fill("4");
      await page.getByRole("button", { name: "Run pump" }).click();
      await expect(page.getByRole("status").filter({ hasText: /Applied on mint: manual_watering_started/i })).toBeVisible();
      await waitForZoneCondition("mint", (z) => z.latest.pump_on === true, 8000, "mint manual water");

      // Auto mode
      await page.getByRole("button", { name: "Auto mode" }).click();
      await expect(page.getByRole("status").filter({ hasText: /Applied on mint: mode_auto/i })).toBeVisible();

      // Valid decimal thresholds
      await page.locator("#low-mint").fill("35.5");
      await page.locator("#high-mint").fill("55.5");
      await page.getByRole("button", { name: "Save thresholds" }).click();
      await expect(page.getByRole("status").filter({ hasText: /Applied on mint: thresholds_updated/i })).toBeVisible();
      await waitForZoneCondition("mint", (z) => z.latest.low_threshold === 35.5 && z.latest.high_threshold === 55.5, 8000, "mint thresholds");

      // Audit table shows persisted Applied commands + Duplicates column header
      await expect(page.getByRole("columnheader", { name: "Duplicates" })).toBeVisible();
      await expect(page.locator("table tbody").getByText("Thresholds Updated").first()).toBeVisible();

      // Exercise status banner dismissal control
      const dismissBtn = page.getByRole("button", { name: "Dismiss status message" });
      await expect(dismissBtn).toBeVisible();
      await dismissBtn.click();
      await expect(dismissBtn).toBeHidden();

      // Reload persists backend state
      await page.reload();
      await waitForLiveWs(page);
      await page.getByRole("tab", { name: /Mint/i }).click();
      await expect(page.getByText("Live: 35.5–55.5%")).toBeVisible();
    } finally {
      await restoreZone("mint");
    }
  });

  test("duration and threshold input boundaries leave prior settings intact", async ({ page }) => {
    try {
      await openApp(page, "automation");
      await waitForLiveWs(page);
      await page.getByRole("tab", { name: /Aloe/i }).click();
      await expect(page.getByText("Live: 15–32%")).toBeVisible();

      // Manual water duration invalid values: blank, 0, 17, -1, 2.5
      const dur = page.locator("#water-dur-aloe");
      for (const bad of ["", "0", "17", "-1", "2.5"]) {
        await dur.fill(bad);
        await page.getByRole("button", { name: "Run pump" }).click();
        await expect(page.getByRole("alert").filter({ hasText: /whole number between 1 and 16/i })).toBeVisible();
      }

      // Valid duration extremes 1 and 16 accepted
      await dur.fill("1");
      await page.getByRole("button", { name: "Run pump" }).click();
      await expect(page.getByRole("status").filter({ hasText: /manual_watering_started/i })).toBeVisible();
      await dur.fill("16");
      await page.getByRole("button", { name: "Run pump" }).click();
      await expect(page.getByRole("status").filter({ hasText: /manual_watering_started/i })).toBeVisible();
      await page.getByRole("button", { name: "Auto mode" }).click();

      // Threshold invalid values: equal, reversed, blank, out-of-range
      const low = page.locator("#low-aloe");
      const high = page.locator("#high-aloe");
      for (const [l, h] of [
        ["40", "40"],
        ["60", "40"],
        ["", "50"],
        ["-1", "50"],
        ["20", "101"],
      ]) {
        await low.fill(l);
        await high.fill(h);
        await page.getByRole("button", { name: "Save thresholds" }).click();
        await expect(page.getByText("Live: 15–32%")).toBeVisible();
      }

      // API direct boundary check for nonnumeric + 0/100 extreme
      const nonNum = await apiPost<{ detail: string }>("/api/zones/aloe/commands", {
        action: "set_thresholds",
        params: { low: "abc", high: 50 },
      });
      expect(nonNum.status).toBe(422);

      // Valid documented extreme 0..100
      await low.fill("0");
      await high.fill("100");
      await page.getByRole("button", { name: "Save thresholds" }).click();
      await expect(page.getByRole("status").filter({ hasText: /Applied on aloe: thresholds_updated/i })).toBeVisible();
      await waitForZoneCondition("aloe", (z) => z.latest.low_threshold === 0 && z.latest.high_threshold === 100, 8000, "0-100 band");
    } finally {
      await restoreZone("aloe");
    }
  });

  test("reset without vs with clearing faults", async ({ page }) => {
    try {
      await sendCommandAndWait("aloe", { action: "set_fault", params: { fault: "invalid_soil", enabled: true } });
      await waitForZoneCondition("aloe", (z) => (z.latest.faults ?? []).includes("invalid_soil"), 8000, "invalid_soil on");

      await openApp(page, "automation");
      await waitForLiveWs(page);
      await page.getByRole("tab", { name: /Aloe/i }).click();

      // Default checkbox unchecked: reset must NOT clear active fault
      const cb = page.getByLabel(/Also clear active simulated faults on reset/i);
      await expect(cb).not.toBeChecked();
      await page.getByRole("button", { name: /Reset controller|Reset timeout lockout/i }).click();
      await expect(page.getByRole("status").filter({ hasText: /Applied on aloe: reset_complete/i })).toBeVisible();
      await page.waitForTimeout(2500);
      const afterKeep = await apiGet<{ zones: Array<{ zone: string; latest: { faults?: string[] } }> }>("/api/zones");
      expect(afterKeep.body.zones.find((z) => z.zone === "aloe")?.latest.faults).toContain("invalid_soil");

      // Checked: reset clears faults
      await cb.check();
      await page.getByRole("button", { name: /Reset controller|Reset timeout lockout/i }).click();
      await expect(page.getByRole("status").filter({ hasText: /Applied on aloe: reset_complete/i })).toBeVisible();
      await waitForZoneCondition("aloe", (z) => (z.latest.faults ?? []).length === 0, 8000, "faults cleared");
    } finally {
      await restoreZone("aloe");
    }
  });

  test("pending edits survive telemetry tick, double click, zone switch, and two-tab sync", async ({ browser, page }) => {
    const secondContext = await browser.newContext();
    const tab2 = await secondContext.newPage();
    try {
      await openApp(page, "automation");
      await waitForLiveWs(page);
      await page.getByRole("tab", { name: /Orchid/i }).click();

      await openApp(tab2, "automation");
      await waitForLiveWs(tab2);
      await tab2.getByRole("tab", { name: /Orchid/i }).click();

      // Edit threshold without saving and wait for >2s telemetry tick
      const low = page.locator("#low-orchid");
      await low.fill("27.5");
      await page.waitForTimeout(3000);
      await expect(low).toHaveValue("27.5");

      // Double-click Save thresholds
      await page.locator("#high-orchid").fill("62.5");
      const saveBtn = page.getByRole("button", { name: "Save thresholds" });
      await saveBtn.dblclick();
      await expect(page.getByRole("status").filter({ hasText: /Applied on orchid: thresholds_updated/i })).toBeVisible();

      // Tab 2 receives live command update via WS without reload
      await expect(tab2.getByText("Live: 27.5–62.5%")).toBeVisible({ timeout: 10_000 });

      // Zone switch while command is in flight: issue command on Orchid, immediately click Tomato
      await page.getByRole("button", { name: "Pump off" }).click();
      await page.getByRole("tab", { name: /Tomato/i }).click();
      await waitForZoneCondition("orchid", (z) => z.latest.mode === "off", 8000, "orchid off");
      const tomatoCheck = await apiGet<{ zones: Array<{ zone: string; latest: { mode?: string } }> }>("/api/zones");
      expect(tomatoCheck.body.zones.find((z) => z.zone === "tomato")?.latest.mode).toBe("auto");

      // Check commands API recorded clean applied entries
      const cmds = await apiGet<{ items: CommandApiItem[] }>("/api/zones/orchid/commands?limit=10");
      expect(cmds.body.items.some((c) => c.action === "set_thresholds" && c.status === "applied")).toBe(true);
    } finally {
      await secondContext.close();
      await restoreZone("orchid");
    }
  });

  test("@quick dismissed completion stays hidden when the pending POST arrives late", async ({ page }) => {
    // Let the real MQTT acknowledgement reach the UI before releasing the HTTP 202.
    let release!: () => void;
    const gate = new Promise<void>(resolve => { release = resolve; });
    await page.route("**/api/zones/mint/commands", async route => {
      if (route.request().method() !== "POST") return route.continue();
      const response = await route.fetch();
      await gate;
      await route.fulfill({ response });
    });
    try {
      await openApp(page, "automation");
      await waitForLiveWs(page);
      await page.getByRole("tab", { name: /Mint/i }).click();
      const off = page.getByRole("button", { name: "Pump off", exact: true });
      await off.click();
      await expect(page.getByRole("status").filter({ hasText: /Applied on mint: mode_off/i })).toBeVisible();
      const dismiss = page.getByRole("button", { name: "Dismiss status message" });
      await dismiss.click();
      await expect(dismiss).toBeHidden();
      release();
      // The button returns from "Pending…" only after the POST handler finishes.
      await expect(off).toBeEnabled();
      await expect(dismiss).toBeHidden({ timeout: 2000 });
      await page.getByRole("button", { name: "Auto mode" }).click();
      await expect(page.getByRole("status").filter({ hasText: /Applied on mint: mode_auto/i })).toBeVisible();
    } finally {
      release();
      await restoreZone("mint");
    }
  });

  test("@quick fallback still reports success and a late socket result cannot revive it", async ({ page }) => {
    let releaseAck: (() => void) | undefined;
    await page.routeWebSocket(/\/ws(?:\?|$)/, socket => {
      const server = socket.connectToServer();
      server.onMessage(message => {
        const event = JSON.parse(String(message));
        if (event.type === "command" && event.data.zone === "mint" &&
            event.data.action === "off" && event.data.status === "applied") {
          releaseAck = () => {
            socket.send(message);
            // The following frame confirms the browser processed the buffered ack.
            socket.send(JSON.stringify({ type: "status", data: { mqtt_connected: false } }));
          };
        } else {
          socket.send(message);
        }
      });
    });
    try {
      await openApp(page, "automation");
      await waitForLiveWs(page);
      await page.getByRole("tab", { name: /Mint/i }).click();
      const polled = page.waitForResponse(r => r.url().includes("/mint/commands/") && r.ok());
      await page.getByRole("button", { name: "Pump off", exact: true }).click();
      await polled;
      await expect(page.getByRole("status").filter({ hasText: /Applied on mint: mode_off/i })).toBeVisible();
      const dismiss = page.getByRole("button", { name: "Dismiss status message" });
      await dismiss.click();
      await expect(dismiss).toBeHidden();
      await expect.poll(() => Boolean(releaseAck)).toBe(true);
      releaseAck!();
      await expect(page.getByText(/MQTT broker disconnected/)).toBeVisible();
      await expect(dismiss).toBeHidden({ timeout: 2000 });
    } finally {
      await restoreZone("mint");
    }
  });
});
