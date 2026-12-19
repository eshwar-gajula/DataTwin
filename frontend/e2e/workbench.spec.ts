import { expect, test } from "@playwright/test";
import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";

test("uploads, compares, reconciles and downloads a report", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Compare two versions with confidence." })).toBeVisible();

  await page.getByLabel("Choose Previous version CSV or Excel workbook").setInputFiles({
    name: "baseline.csv",
    mimeType: "text/csv",
    buffer: Buffer.from("id,name\n00123,Ravi\n00124,Mina\n"),
  });
  await page.getByLabel("Choose New version CSV or Excel workbook").setInputFiles({
    name: "updated.csv",
    mimeType: "text/csv",
    buffer: Buffer.from("id,name\n00123,Ravi K\n00125,Noor\n"),
  });

  await page.locator("details.schema-preview summary").first().click();
  await expect(page.getByText("First five source rows").first()).toBeVisible();
  await page.getByRole("checkbox", { name: "Use id as a matching key" }).check();
  await page.getByRole("button", { name: "Check matching keys" }).click();
  await expect(page.getByText("Every selected key is present and unique")).toBeVisible();
  await page.getByRole("button", { name: /Start comparison/ }).click();
  await expect(page.getByRole("heading", { name: "Your comparison, at a glance" })).toBeVisible({ timeout: 20_000 });

  await page.getByRole("tab", { name: /Modified:/ }).click();
  await page.getByRole("button", { name: /Inspect record id: 00123/ }).click();
  const recordDrawer = page.getByRole("dialog");
  await expect(recordDrawer.getByText("Ravi K")).toBeVisible();
  await page.getByRole("button", { name: /Accept new/ }).click();
  await page.getByRole("button", { name: "Confirm decision" }).click();
  await expect(recordDrawer.getByRole("heading", { name: "accept new", exact: true })).toBeVisible();
  await recordDrawer.getByRole("button", { name: "Close record details" }).click();

  await page.getByLabel("Report format").selectOption("html");
  await page.getByRole("button", { name: /Export report/ }).click();
  await expect(page.getByText("Your report is ready.")).toBeVisible({ timeout: 20_000 });
  const downloadPromise = page.waitForEvent("download");
  await page.getByRole("link", { name: "Download" }).click();
  const download = await downloadPromise;
  expect(download.suggestedFilename()).toMatch(/^DataTwin-.*\.html$/);
});

test("compares the example Boston files and exports the duplicate-key review", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Choose Previous version CSV or Excel workbook").setInputFiles(
    fileURLToPath(new URL("../../examples/Boston-house-price-data.csv", import.meta.url)),
  );
  await page.getByLabel("Choose New version CSV or Excel workbook").setInputFiles(
    fileURLToPath(
      new URL("../../examples/boston_house_prices_group_augmented_half_modified.csv", import.meta.url),
    ),
  );

  await expect(page.getByText("Boston-house-price-data.csv", { exact: true }).first()).toBeVisible();
  await expect(
    page.getByText("boston_house_prices_group_augmented_half_modified.csv", { exact: true }).first(),
  ).toBeVisible();
  await page.getByRole("checkbox", { name: "Use CRIM as a matching key" }).check();
  await page.getByRole("button", { name: "Check matching keys" }).click();
  await expect(page.getByText("Some rows need key review")).toBeVisible();
  await expect(page.getByText(/Dataset A has repeated matching keys/)).toBeVisible();
  await expect(page.getByText(/Dataset B has repeated matching keys/)).toBeVisible();

  await page.getByRole("button", { name: /Start comparison/ }).click();
  await expect(
    page.getByRole("heading", { name: "Your comparison, at a glance" }),
  ).toBeVisible({ timeout: 20_000 });
  const modifiedCard = page.locator(".summary-card").filter({ hasText: "Matched records with changes" });
  await expect(modifiedCard).toContainText("0");
  const reviewCard = page.locator(".summary-card").filter({ hasText: "Null or duplicate keys" });
  await expect(reviewCard).toContainText("134");

  await page.getByLabel("Report format").selectOption("json");
  await page.getByRole("button", { name: /Export report/ }).click();
  await expect(page.getByText("Your report is ready.")).toBeVisible({ timeout: 20_000 });
  const downloadPromise = page.waitForEvent("download");
  await page.getByRole("link", { name: "Download" }).click();
  const download = await downloadPromise;
  expect(download.suggestedFilename()).toMatch(/^DataTwin-.*\.json$/);
  const downloaded = await readFile(await download.path(), "utf8");
  const report = JSON.parse(downloaded) as {
    metadata: { summary: { counts: { ambiguous: number; modified: number } } };
    results: { modified: unknown[]; ambiguous: unknown[] };
  };
  expect(report.metadata.summary.counts).toMatchObject({ ambiguous: 134, modified: 0 });
  expect(report.results.modified).toHaveLength(0);
  expect(report.results.ambiguous.length).toBeGreaterThan(0);
});
