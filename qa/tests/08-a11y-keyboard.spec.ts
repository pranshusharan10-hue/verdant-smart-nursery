import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { clickNav, openApp, waitForLiveWs } from "./helpers";

const PAGES = [
  { label: "Overview", hash: "overview" },
  { label: "Zones", hash: "zones" },
  { label: "Analytics", hash: "analytics" },
  { label: "Automation", hash: "automation" },
  { label: "Alerts", hash: "alerts" },
  { label: "Simulation Lab", hash: "lab" },
] as const;

test.describe("Accessibility and Keyboard Navigation", () => {
  test("@quick axe-core scan reports zero critical/serious violations across all 6 pages", async ({ page }, testInfo) => {
    // Run axe-core once in Chromium to avoid redundant slow scans across engines;
    // keyboard checks below still execute on every browser project.
    test.skip(testInfo.project.name !== "chromium-desktop", "axe-core scan runs on chromium-desktop");
    test.setTimeout(90_000);

    await openApp(page, "overview");
    await waitForLiveWs(page);

    const summary: Array<{
      page: string;
      violations: Array<{
        id: string;
        impact: string | null | undefined;
        help: string;
        nodes: number;
        targets: string[];
      }>;
    }> = [];
    const blocking: string[] = [];

    for (const p of PAGES) {
      await clickNav(page, p.label);
      await expect(page).toHaveURL(new RegExp(`#${p.hash}$`));
      await page.waitForTimeout(300);

      const results = await new AxeBuilder({ page })
        .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
        .analyze();

      const compact = results.violations.map((v) => ({
        id: v.id,
        impact: v.impact,
        help: v.help,
        nodes: v.nodes.length,
        targets: v.nodes.slice(0, 5).map((n) => n.target.join(" ")),
      }));
      summary.push({ page: p.hash, violations: compact });

      for (const v of compact) {
        if (v.impact === "critical" || v.impact === "serious") {
          blocking.push(`${p.hash}: [${v.impact}] ${v.id} (${v.nodes} nodes) - ${v.help} :: ${v.targets.join(", ")}`);
        }
      }
    }

    const outDir = path.join(process.cwd(), "artifacts");
    fs.mkdirSync(outDir, { recursive: true });
    fs.writeFileSync(path.join(outDir, "axe-report.json"), JSON.stringify(summary, null, 2));

    expect(blocking, `Blocking axe-core violations:\n${blocking.join("\n")}`).toEqual([]);
  });

  test("@quick keyboard Tab/Enter navigation reaches nav items and zone controls", async ({ page }) => {
    await openApp(page, "overview");
    await waitForLiveWs(page);

    // Activate Analytics via keyboard focus + Enter
    const analyticsNav = page
      .getByRole("navigation", { name: "Primary navigation" })
      .getByRole("button", { name: /^Analytics/ });
    await analyticsNav.focus();
    await expect(analyticsNav).toBeFocused();
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/#analytics$/);
    await expect(analyticsNav).toHaveAttribute("aria-current", "page");

    // Verify landmark roles exist
    await expect(page.getByRole("banner")).toBeVisible();
    await expect(page.getByRole("main")).toBeVisible();
    await expect(page.getByRole("navigation", { name: "Primary navigation" })).toBeVisible();

    // Move to Automation via Space key and verify focusable form controls
    const automationNav = page
      .getByRole("navigation", { name: "Primary navigation" })
      .getByRole("button", { name: /^Automation/ });
    await automationNav.focus();
    await page.keyboard.press("Space");
    await expect(page).toHaveURL(/#automation$/);

    const tomatoTab = page.getByRole("tab", { name: /Tomato/i });
    await tomatoTab.focus();
    await page.keyboard.press("ArrowRight");
    await expect(page.getByRole("tab", { name: /Aloe/i })).toBeFocused();
    await expect(page.getByRole("tab", { name: /Aloe/i })).toHaveAttribute("aria-selected", "true");

    // Ensure sequential Tab lands on an interactive element with visible document focus
    await page.keyboard.press("Tab");
    const focusedTag = await page.evaluate(() => document.activeElement?.tagName ?? "");
    expect(["BUTTON", "INPUT", "SELECT", "A"]).toContain(focusedTag);
  });
});
