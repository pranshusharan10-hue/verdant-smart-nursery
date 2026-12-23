import { expect, test } from "@playwright/test";
import { clickNav, openApp, waitForLiveWs } from "./helpers";

const VIEWPORTS = [
  { name: "mobile-390x844", width: 390, height: 844, drawer: true },
  { name: "tablet-768x1024", width: 768, height: 1024, drawer: true },
  { name: "desktop-1440x900", width: 1440, height: 900, drawer: false },
] as const;

const PAGES = [
  { label: "Overview", hash: "overview" },
  { label: "Zones", hash: "zones" },
  { label: "Analytics", hash: "analytics" },
  { label: "Automation", hash: "automation" },
  { label: "Alerts", hash: "alerts" },
  { label: "Simulation Lab", hash: "lab" },
] as const;

test.describe("Responsive layouts and drawer keyboard handling", () => {
  for (const vp of VIEWPORTS) {
    test(`@quick ${vp.name}: zero horizontal overflow and reachable controls across all 6 pages`, async ({ page }) => {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      await openApp(page, "overview");
      await waitForLiveWs(page);

      for (const p of PAGES) {
        if (vp.drawer) {
          await page.getByRole("button", { name: "Open navigation menu" }).click();
          const dialog = page.getByRole("dialog", { name: "Navigation menu" });
          await expect(dialog).toBeVisible();
          await dialog.getByRole("button", { name: new RegExp(`^${p.label}`) }).click();
          await expect(dialog).toBeHidden();
        } else {
          await clickNav(page, p.label);
        }
        await expect(page).toHaveURL(new RegExp(`#${p.hash}$`));

        const dims = await page.evaluate(() => ({
          scrollWidth: document.documentElement.scrollWidth,
          innerWidth: window.innerWidth,
        }));
        expect(dims.scrollWidth, `${vp.name} #${p.hash} overflow`).toBeLessThanOrEqual(dims.innerWidth + 1);

        // Header SIMULATED badge must remain visible & unclipped
        const simBox = await page.getByText("SIMULATED", { exact: true }).boundingBox();
        expect(simBox).not.toBeNull();
        expect(simBox!.x + simBox!.width).toBeLessThanOrEqual(vp.width + 1);
      }

      if (vp.drawer) {
        // Test Escape closes mobile drawer
        await page.getByRole("button", { name: "Open navigation menu" }).click();
        const dialog = page.getByRole("dialog", { name: "Navigation menu" });
        await expect(dialog).toBeVisible();
        await page.keyboard.press("Escape");
        await expect(dialog).toBeHidden();

        // Test backdrop click closes mobile drawer
        await page.getByRole("button", { name: "Open navigation menu" }).click();
        await expect(dialog).toBeVisible();
        await page.getByRole("button", { name: "Close navigation backdrop" }).click({ position: { x: vp.width - 12, y: 120 } });
        await expect(dialog).toBeHidden();
      }
    });
  }
});
