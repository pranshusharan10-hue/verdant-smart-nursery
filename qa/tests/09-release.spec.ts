import { expect, test } from "@playwright/test";
import { randomUUID } from "node:crypto";
import {
  apiGet, apiPost, openApp, qaPsql, restoreZone, waitForLiveWs, waitForZoneCondition,
  type CommandApiItem,
} from "./helpers";

test("@quick reconnect opens a fresh socket and resumes live readings", async ({ page }) => {
  await openApp(page);
  await waitForLiveWs(page);
  const connected = page.waitForEvent("websocket", socket => socket.url().includes("/ws"));
  await page.getByRole("button", { name: "Reconnect live stream" }).click();
  const socket = await connected;
  await waitForLiveWs(page);
  await socket.waitForEvent("framereceived", frame => JSON.parse(String(frame.payload)).type === "telemetry");
  await expect.poll(async () => (await apiGet<{ ws_clients: number }>("/health")).body.ws_clients).toBe(1);
});

test("@quick live chart caps a populated history at 60 and date filters stay isolated", async ({ page }) => {
  // Supply a deterministic full window even on a fresh 10-second CI database.
  await page.route("**/api/zones/tomato/history?limit=120", async route => {
    const response = await route.fetch();
    const data = await response.json();
    const row = data.items[0];
    const items = Array.from({ length: 120 }, (_, i) => ({
      ...row, id: row.id - i, seq: row.seq - i,
      timestamp: new Date(Date.parse(row.timestamp) - i * 2000).toISOString(),
    }));
    await route.fulfill({ response, json: { ...data, items, count: items.length } });
  });
  await openApp(page, "analytics");
  await expect(page.getByText(/Showing 120 readings/)).toBeVisible();
  await page.getByRole("button", { name: "60 pts" }).click();
  await expect(page.getByText(/Showing 60 readings/)).toBeVisible();
  const from = page.getByLabel("From (local time)");
  const to = page.getByLabel("To (local time)");
  await from.fill("2000-02-01T12:00");
  await to.fill("2000-01-01T12:00");
  await page.getByRole("button", { name: "Apply range" }).click();
  await expect(page.getByText(/Choose a start time earlier/)).toBeVisible();
  await from.fill("1999-12-01T12:00");
  const response = page.waitForResponse(res => res.url().includes("since=") && res.url().includes("until="));
  await page.getByRole("button", { name: "Apply range" }).click();
  expect((await response).status()).toBe(200);
  await expect(page.getByText("No readings in this range.")).toBeVisible();
  await page.getByRole("button", { name: "Back to live" }).click();
  await expect(page.getByText(/Showing 120 readings/)).toBeVisible();
});

test("older alerts, search, clear and active-only across a newer clear", async ({ page }) => {
  const key = randomUUID();
  // Insert only test events into the disposable QA project. No device commands.
  qaPsql(`INSERT INTO alert_events (zone,device_id,alert_type,severity,state,message,recorded_at)
    SELECT 'aloe','sim-aloe','motion','info','event','${key} event ' || i, now()
      FROM generate_series(1,27) i;
    INSERT INTO alert_events (zone,device_id,alert_type,severity,state,message,recorded_at)
    VALUES ('aloe','sim-aloe','qa_test','warning','active','${key} opened',now()),
           ('aloe','sim-aloe','qa_test','info','cleared','${key} resolved',now());`);
  const { body } = await apiGet<{ items: { id: number }[] }>(`/api/alerts?q=${key}&alert_type=qa_test`);
  expect(body.items).toHaveLength(2);
  const active = await apiGet<{ count: number }>(
    `/api/alerts?active_only=true&before_id=${body.items[0].id}&q=${key}%20opened`);
  expect(active.status).toBe(200);
  expect(active.body.count).toBe(0);
  await openApp(page, "alerts");
  await page.getByLabel("Search alert messages").fill(key.toUpperCase());
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await page.locator("#alert-type-filter").selectOption("motion");
  await expect(page.getByText(/Showing 25 events · Page 1/)).toBeVisible();
  await expect(page.getByText(`${key} event 27`, { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Older events" }).click();
  await expect(page.getByText(/Showing 2 events · Page 2/)).toBeVisible();
  await expect(page.getByText(`${key} event 1`, { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Older events" })).toBeDisabled();
  await page.getByRole("button", { name: "Newer events" }).click();
  await expect(page.getByText(/Showing 25 events · Page 1/)).toBeVisible();
  await page.getByRole("button", { name: "Clear filters" }).click();
  await expect(page.getByLabel("Search alert messages")).toHaveValue("");
  await expect(page.locator("#alert-type-filter")).toHaveValue("all");
});

test("Lab command TTL, idempotency, ID conflicts and blank or collapsed thresholds", async ({ page }) => {
  try {
    await openApp(page, "lab");
    await waitForLiveWs(page);
    await page.getByRole("tab", { name: /Mint/i }).click();
    await page.getByLabel("Command expiry").selectOption("5");
    await page.getByText("Test duplicate commands").click();
    await page.getByRole("button", { name: "Generate ID" }).click();
    const id = await page.getByLabel("Optional command ID").inputValue();
    expect(id).toHaveLength(36);
    const sendOff = async () => {
      const response = page.waitForResponse(r => r.url().endsWith("/mint/commands") && r.request().method() === "POST");
      await page.getByRole("button", { name: "Pump off", exact: true }).click();
      return response;
    };
    const first = await sendOff();
    expect(first.status()).toBe(202);
    const command: CommandApiItem = await first.json();
    expect(command.command_id).toBe(id);
    expect(Date.parse(command.expires_at) - Date.parse(command.issued_at)).toBe(5000);
    const second = await sendOff();
    expect(second.status()).toBe(200);
    expect((await second.json()).duplicate).toBe(true);
    for (const [zone, action] of [["mint", "auto"], ["aloe", "off"]]) {
      expect((await apiPost(`/api/zones/${zone}/commands`, { command_id: id, action })).status).toBe(409);
    }
    await page.locator("#low-mint").fill("");
    await page.getByRole("button", { name: "Save thresholds" }).click();
    await expect(page.getByText("Enter valid numbers for both thresholds.")).toBeVisible();
    await page.locator("#low-mint").fill("35.001");
    await page.locator("#high-mint").fill("35.002");
    await page.getByRole("button", { name: "Save thresholds" }).click();
    await expect(page.getByText(/Use at most two decimal places/)).toBeVisible();
  } finally {
    await restoreZone("mint");
  }
});

test("Lab input overrides travel through MQTT, telemetry and the alert rules", async ({ page }) => {
  try {
    await openApp(page, "lab");
    await page.getByRole("tab", { name: /Orchid/i }).click();
    await waitForZoneCondition("orchid", z => !z.latest.pir_state);
    for (const label of ["PIR motion", "Heat spike", "Air sensor spike"]) {
      const card = page.locator("div.rounded-lg.border").filter({ has: page.getByText(label, { exact: true }) }).first();
      await card.getByRole("button", { name: "Inject" }).click();
      await expect(card.getByRole("button", { name: "Disable" })).toBeVisible();
    }
    const row = await waitForZoneCondition("orchid", z => !!(z.latest.pir_state &&
      z.latest.high_temp_warning && z.latest.mq135_trend_warning), 15000, "combined overrides");
    expect(row.latest.temperature_c).toBe(38);
    expect(row.latest.mq135_raw).toBe(650);
    expect(row.active_alerts.map(a => a.alert_type)).toEqual(expect.arrayContaining(["high_temp", "mq135_trend"]));
    await page.getByRole("button", { name: "Clear all" }).click();
    await waitForZoneCondition("orchid", z => z.latest.faults?.length === 0 && z.latest.temperature_c < 38);
  } finally {
    await restoreZone("orchid");
  }
});
