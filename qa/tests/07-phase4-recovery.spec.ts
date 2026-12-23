import { expect, test } from "@playwright/test";
import { randomUUID } from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import {
  apiGet,
  apiPost,
  openApp,
  qaBrokerCmd,
  qaBrokerPub,
  qaPsql,
  restoreZone,
  sendCommandAndWait,
  waitForLiveWs,
  waitForZoneCondition,
  type CommandApiItem,
  type ZoneApiItem,
} from "./helpers";

interface DemoStatusApi {
  run_id: string | null;
  status: string;
  summary: string | null;
  restore_available: boolean;
  failure_explanation: string | null;
  steps: Array<{ id: string; status: string; observed: string | null }>;
  evidence: Record<string, unknown>;
}

async function waitDemoStatus(
  predicate: (s: DemoStatusApi) => boolean,
  timeoutMs = 75_000,
): Promise<DemoStatusApi> {
  const deadline = Date.now() + timeoutMs;
  let last: DemoStatusApi | null = null;
  while (Date.now() < deadline) {
    const res = await apiGet<DemoStatusApi>("/api/demo/status");
    last = res.body;
    if (predicate(last)) return last;
    await new Promise((r) => setTimeout(r, 600));
  }
  throw new Error(`Timed out waiting for demo status. Last: ${JSON.stringify(last)}`);
}

test.describe("Phase 4 | Guided Failure Recovery & Broker Resilience", () => {
  test("one-click demo PASS, overlap 409, timestamped cutoff evidence, restore, and repeat run", async ({ page }) => {
    test.setTimeout(180_000);
    const metrics: Record<string, unknown> = { runs: [] };
    try {
      await restoreZone("tomato");
      await openApp(page, "lab");
      await waitForLiveWs(page);

      // Run 1 via UI one-click Start Demo
      const startBtn = page.getByRole("button", { name: /Start Demo/i });
      await expect(startBtn).toBeEnabled();
      await startBtn.click();

      // Overlap protection: UI disables Start Demo and API rejects concurrent start with 409
      await expect(page.getByRole("button", { name: /Demo running/i })).toBeDisabled();
      const overlap = await apiPost<DemoStatusApi>("/api/demo/start", {});
      expect(overlap.status).toBe(409);

      // Wait for real full execution (~35-45s)
      const done1 = await waitDemoStatus((s) => s.status === "passed" || s.status === "failed", 80_000);
      expect(done1.failure_explanation).toBeNull();
      expect(done1.status).toBe("passed");
      expect(done1.summary).toBe("PASS");
      expect(done1.steps.every((st) => st.status === "pass")).toBe(true);
      expect(typeof done1.evidence.local_cutoff_at).toBe("string");
      expect(done1.evidence.local_cutoff_reason).toBe("timeout_lock");
      expect(typeof done1.evidence.recovery_duration_seconds).toBe("number");
      expect(Number(done1.evidence.suppressed_ticks)).toBeGreaterThan(0);
      expect(done1.evidence.lockout_command_status).toBe("rejected");
      expect(done1.evidence.lockout_command_reason).toBe("timeout_lock");

      await expect(page.getByText("Result: PASS")).toBeVisible();
      await expect(page.getByRole("tab", { name: /Tomato/i }).getByText("Locked")).toBeVisible();

      // Restore via UI button
      await page.getByRole("button", { name: "Restore" }).click();
      const rest1 = await waitDemoStatus((s) => s.status === "restored" || s.status === "failed", 40_000);
      expect(rest1.status).toBe("restored");
      await waitForZoneCondition("tomato", (z) => !z.latest.locked && !z.stale && (z.latest.faults ?? []).length === 0, 10_000, "tomato restored");

      // Repeated Run 2 via UI
      await page.getByRole("button", { name: /Start Demo/i }).click();
      const done2 = await waitDemoStatus((s) => s.run_id !== done1.run_id && (s.status === "passed" || s.status === "failed"), 80_000);
      expect(done2.status).toBe("passed");
      expect(done2.summary).toBe("PASS");
      await page.getByRole("button", { name: "Restore" }).click();
      const rest2 = await waitDemoStatus((s) => s.status === "restored" || s.status === "failed", 40_000);
      expect(rest2.status).toBe("restored");

      metrics.runs = [
        {
          run: 1,
          local_cutoff_at: done1.evidence.local_cutoff_at,
          local_cutoff_elapsed_seconds: done1.evidence.local_cutoff_elapsed_seconds,
          recovery_duration_seconds: done1.evidence.recovery_duration_seconds,
          suppressed_ticks: done1.evidence.suppressed_ticks,
          restore_duration_seconds: rest1.evidence.restore_duration_seconds,
        },
        {
          run: 2,
          local_cutoff_at: done2.evidence.local_cutoff_at,
          local_cutoff_elapsed_seconds: done2.evidence.local_cutoff_elapsed_seconds,
          recovery_duration_seconds: done2.evidence.recovery_duration_seconds,
          suppressed_ticks: done2.evidence.suppressed_ticks,
          restore_duration_seconds: rest2.evidence.restore_duration_seconds,
        },
      ];
      fs.mkdirSync(path.join(process.cwd(), "artifacts"), { recursive: true });
      fs.writeFileSync(path.join(process.cwd(), "artifacts", "phase4-metrics.json"), JSON.stringify(metrics, null, 2));
    } finally {
      await apiPost("/api/demo/restore", {}).catch(() => null);
      await restoreZone("tomato");
    }
  });

  test("restore during interrupted mid-blackout demo restores original custom thresholds", async ({ page }) => {
    test.setTimeout(120_000);
    try {
      await sendCommandAndWait("tomato", { action: "set_thresholds", params: { low: 28, high: 58 } });
      await waitForZoneCondition("tomato", (z) => z.latest.low_threshold === 28 && z.latest.high_threshold === 58, 8000, "custom thresholds");

      await openApp(page, "lab");
      await waitForLiveWs(page);
      await page.getByRole("button", { name: /Start Demo/i }).click();

      // Wait until blackout step is passed (Tomato currently blacked out!)
      await waitDemoStatus(
        (s) => s.steps.find((st) => st.id === "blackout")?.status === "pass",
        20_000,
      );

      // Interrupt mid-blackout via Restore button
      await page.getByRole("button", { name: "Restore" }).click();
      const restored = await waitDemoStatus((s) => s.status === "restored" || s.status === "failed", 45_000);
      expect(restored.status).toBe("restored");

      const tomato = await waitForZoneCondition(
        "tomato",
        (z) => !z.latest.locked && !z.stale && z.latest.low_threshold === 28 && z.latest.high_threshold === 58 && (z.latest.faults ?? []).length === 0,
        10_000,
        "custom thresholds restored",
      );
      expect(tomato.latest.low_threshold).toBe(28);
      expect(tomato.latest.high_threshold).toBe(58);
    } finally {
      await restoreZone("tomato");
    }
  });

  test("combined faults, duplicate commands, and expired MQTT command", async () => {
    try {
      // Combined stuck_soil + invalid_soil: invalid protection must halt pump immediately
      await sendCommandAndWait("aloe", { action: "manual_water", params: { duration_seconds: 10 } });
      await sendCommandAndWait("aloe", { action: "set_fault", params: { fault: "stuck_soil", enabled: true } });
      await sendCommandAndWait("aloe", { action: "set_fault", params: { fault: "invalid_soil", enabled: true } });
      const halted = await waitForZoneCondition(
        "aloe",
        (z) => z.latest.soil_percent === null && z.latest.pump_on === false && z.latest.reason === "invalid_soil",
        10_000,
        "combined fault halts pump",
      );
      expect(halted.latest.faults).toEqual(expect.arrayContaining(["invalid_soil", "stuck_soil"]));

      // Duplicate command (HTTP 200 idempotency + raw MQTT replay duplicate_count)
      const dupId = randomUUID();
      const first = await sendCommandAndWait("mint", { command_id: dupId, action: "set_rain", params: { enabled: true } });
      expect(first.status).toBe("applied");
      const httpDup = await apiPost<CommandApiItem & { duplicate: boolean }>("/api/zones/mint/commands", {
        command_id: dupId,
        action: "set_rain",
        params: { enabled: true },
      });
      expect(httpDup.status).toBe(200);
      expect(httpDup.body.duplicate).toBe(true);

      qaBrokerPub(
        "nursery/v1/sim-mint/command",
        JSON.stringify({
          schema_version: 1,
          command_id: dupId,
          device_id: "sim-mint",
          zone: "mint",
          action: "set_rain",
          params: { enabled: false },
          issued_at: first.issued_at,
          expires_at: first.expires_at,
          source: "api",
        }),
      );
      await new Promise((r) => setTimeout(r, 1500));
      const dupCheck = await apiGet<CommandApiItem>(`/api/zones/mint/commands/${dupId}`);
      expect(dupCheck.body.status).toBe("applied");
      expect(dupCheck.body.duplicate_count).toBeGreaterThanOrEqual(1);

      // Expired MQTT command rejected without executing (Mint rain must stay true)
      const expId = randomUUID();
      const pastIso = new Date(Date.now() - 30_000).toISOString();
      qaBrokerPub(
        "nursery/v1/sim-mint/command",
        JSON.stringify({
          schema_version: 1,
          command_id: expId,
          device_id: "sim-mint",
          zone: "mint",
          action: "set_rain",
          params: { enabled: false },
          issued_at: pastIso,
          expires_at: pastIso,
          source: "api",
        }),
      );
      await new Promise((r) => setTimeout(r, 2000));
      const mintState = await apiGet<{ zones: ZoneApiItem[] }>("/api/zones");
      expect(mintState.body.zones.find((z) => z.zone === "mint")?.latest.rain).toBe(true);
    } finally {
      await restoreZone("aloe");
      await restoreZone("mint");
    }
  });

  test("isolated broker stop/restart recovers resubscription, WS stream, and DB history without volume reset", async ({ page }) => {
    test.setTimeout(90_000);
    await openApp(page, "overview");
    await waitForLiveWs(page);

    const rowsBefore = Number(qaPsql("SELECT COUNT(*) FROM telemetry;"));
    const preZones = await apiGet<{ zones: ZoneApiItem[] }>("/api/zones");
    const preSeqs = Object.fromEntries(preZones.body.zones.map((z) => [z.zone, z.latest.seq]));
    const stopStart = Date.now();

    try {
      qaBrokerCmd("stop");
      // Verify API genuinely detects MQTT disconnect
      const downDeadline = Date.now() + 10_000;
      let sawDown = false;
      while (Date.now() < downDeadline) {
        const h = await apiGet<{ mqtt_connected: boolean }>("/health");
        if (!h.body.mqtt_connected) {
          sawDown = true;
          break;
        }
        await new Promise((r) => setTimeout(r, 400));
      }
      expect(sawDown).toBe(true);
    } finally {
      // Guarantee broker always comes back even if assertions fail
      qaBrokerCmd("start");
    }

    const restartAt = Date.now();
    // Wait for API health & WS recovery & all 4 zones advancing past preSeqs
    const upDeadline = Date.now() + 35_000;
    let recovered = false;
    while (Date.now() < upDeadline) {
      const h = await apiGet<{ mqtt_connected: boolean; db_connected: boolean }>("/health");
      if (h.body.mqtt_connected && h.body.db_connected) {
        const zRes = await apiGet<{ zones: ZoneApiItem[] }>("/api/zones");
        if (zRes.body.zones.every((z) => !z.stale && z.latest.seq > preSeqs[z.zone])) {
          recovered = true;
          break;
        }
      }
      await new Promise((r) => setTimeout(r, 800));
    }
    expect(recovered).toBe(true);
    await waitForLiveWs(page);

    const rowsAfter = Number(qaPsql("SELECT COUNT(*) FROM telemetry;"));
    const dupKeys = Number(
      qaPsql("SELECT COUNT(*) FROM (SELECT device_id, boot_id, seq FROM telemetry GROUP BY device_id, boot_id, seq HAVING COUNT(*) > 1) d;"),
    );
    expect(rowsAfter).toBeGreaterThan(rowsBefore);
    expect(dupKeys).toBe(0);

    const brokerRecoveryMs = Date.now() - restartAt;
    const totalOutageMs = Date.now() - stopStart;
    fs.mkdirSync(path.join(process.cwd(), "artifacts"), { recursive: true });
    fs.writeFileSync(
      path.join(process.cwd(), "artifacts", "broker-recovery.json"),
      JSON.stringify({ rows_before: rowsBefore, rows_after: rowsAfter, duplicate_keys: dupKeys, broker_recovery_ms: brokerRecoveryMs, total_outage_ms: totalOutageMs }, null, 2),
    );
  });
});
