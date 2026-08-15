import { test, expect } from "@playwright/test";

const fires = {
  type: "FeatureCollection",
  features: [],
  properties: { generated_at: "2026-08-16T12:00:00Z", days: 1, count: 0, sources: [], aoi_bbox: "" },
};

const risk = {
  generated_at: "2026-08-16T12:00:00Z",
  wilayas: [
    {
      code: 50, name: "Bordj Badji Mokhtar", lat: 21.32889, lng: 0.95417,
      fwi: 60, class: "extreme", potential: { available: true, value: 1.2, class: "very-low" },
      fuel: { fuel_factor: 0.02, fuel_class: "very-low", samples: 10000, land_cover: { bare: 0.98 } },
      temp: 42, rh: 10, wind: 30, forecast: [],
    },
    {
      code: 6, name: "Béjaïa", lat: 36.75111, lng: 5.06417,
      fwi: 30, class: "high", potential: { available: true, value: 24, class: "high" },
      fuel: { fuel_factor: 0.8, fuel_class: "high", samples: 10000, land_cover: { trees: 0.7 } },
      temp: 34, rh: 28, wind: 20, forecast: [],
    },
  ],
};

test("fuel-aware and weather-only rankings stay independent", async ({ page }, testInfo) => {
  await page.route("**/fires?**", (route) => route.fulfill({ json: fires }));
  await page.route("**/risk", (route) => route.fulfill({ json: risk }));

  await page.goto("/");
  await page.getByRole("button", { name: /fire risk/i }).click();

  if (testInfo.project.name === "mobile") {
    await page.getByRole("button", { name: /top risk/i }).click();
  }

  await expect(page.getByText("Highest wildfire potential")).toBeVisible();
  const potentialPanel = page.getByText("Highest wildfire potential").locator("..").locator("..");
  await expect(potentialPanel.getByText("Béjaïa")).toBeVisible();
  await expect(potentialPanel.getByText("24", { exact: true })).toBeVisible();

  await page.getByRole("button", { name: "Weather only" }).first().click();
  await expect(page.getByText("Highest fire weather")).toBeVisible();
  const weatherPanel = page.getByText("Highest fire weather").locator("..").locator("..");
  await expect(weatherPanel.getByText("Bordj Badji Mokhtar")).toBeVisible();
  await expect(weatherPanel.getByText("60", { exact: true })).toBeVisible();
});
