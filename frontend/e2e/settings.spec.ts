import { expect, test } from "@playwright/test";
import { loggedIn } from "./helpers";

test("every settings tab opens and the choice is remembered", async ({ page }) => {
  await loggedIn(page);
  await page.goto("/settings");
  const tabs = page.getByRole("tab");
  await expect(tabs.first()).toBeVisible();     // the tabs appear once the settings have loaded; count() does not wait for them
  const count = await tabs.count();
  expect(count).toBeGreaterThan(3);
  for (let i = 0; i < count; i++) {
    await tabs.nth(i).click();
    await expect(tabs.nth(i)).toHaveAttribute("aria-selected", "true");
  }
  await page.reload();
  await expect(tabs.nth(count - 1)).toHaveAttribute("aria-selected", "true");
});

test("the server log shows lines and hides what is searched for nothing", async ({ page }) => {
  await loggedIn(page);
  await page.goto("/settings");
  await page.getByRole("tab", { name: /Mantenimiento/ }).click();
  await page.getByText("Ver el registro").click();
  await expect(page.getByRole("log", { name: "Registro del servidor" })).toBeVisible();
  await page.getByLabel("Buscar en el registro").fill("zzz-nothing-has-this-text");
  await expect(page.getByText("Nada que mostrar con ese filtro.")).toBeVisible();
});

test("the diagnostic runs and reports", async ({ page }) => {
  await loggedIn(page);
  await page.goto("/settings");
  await page.getByRole("tab", { name: /Mantenimiento/ }).click();
  await page.getByRole("button", { name: "Ejecutar el diagnóstico" }).click();
  await expect(page.getByText(/ffmpeg/i).first()).toBeVisible({ timeout: 30_000 });
});
