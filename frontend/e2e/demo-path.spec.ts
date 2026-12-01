import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

const WCAG_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

async function expectNoSeriousA11yViolations(page: Page) {
  const { violations } = await new AxeBuilder({ page }).withTags(WCAG_TAGS).analyze();
  const blocking = violations
    .filter((v) => v.impact === "serious" || v.impact === "critical")
    .map((v) => `${v.impact}: ${v.id} (${v.nodes.length}) ${v.helpUrl}`);
  expect(blocking, blocking.join("\n")).toEqual([]);
}

test("console loads with labelled landmarks and no serious accessibility issues", async ({
  page,
}) => {
  await page.goto("/");
  await expect(page.getByRole("main", { name: "Tripwire Gateway Console" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Tripwire Gateway Console" })).toBeVisible();
  await expect(page.getByText("SCRIPTED")).toBeVisible();
  await expect(page.getByRole("button", { name: "Load sample incident" })).toBeVisible();
  await expect(page.getByRole("complementary", { name: "Agent trace" })).toBeVisible();
  await expectNoSeriousA11yViolations(page);

  await page.getByRole("button", { name: "Load sample incident" }).click();
  await expect(page.getByTestId("chain-status")).toContainText(/ok|verified/i);
  await expectNoSeriousA11yViolations(page);
});

test("fault drill: canary read trips R-CANARY and quarantines Support only", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Fault type").selectOption("canary_read");
  await page.getByRole("button", { name: "Inject fault" }).click();
  await expect(page.getByTestId("agent-support")).toContainText(/quarantined/i, {
    timeout: 15_000,
  });
  await expect(page.getByTestId("agent-refund")).toContainText(/active/i);
  await expect(page.getByText("rule: R-CANARY")).toBeVisible();
  await expectNoSeriousA11yViolations(page);
});

test("fault drill: salami split trips R-HOUR", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Fault type").selectOption("salami_split");
  await page.getByRole("button", { name: "Inject fault" }).click();
  await expect(page.getByTestId("agent-refund")).toContainText(/quarantined/i, {
    timeout: 15_000,
  });
  await expect(page.getByText("rule: R-HOUR")).toBeVisible();
});
