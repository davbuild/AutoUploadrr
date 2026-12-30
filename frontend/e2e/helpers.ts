import { expect, type Page } from "@playwright/test";

declare const process: { env: Record<string, string | undefined> };

export const EMAIL = process.env.E2E_EMAIL ?? "e2e@example.com";
const PASSWORD = process.env.E2E_PASSWORD ?? "e2e-password-long-enough";

export async function login(page: Page, password = PASSWORD) {
  await page.goto("/");
  await page.getByLabel("Correo").fill(EMAIL);
  await page.getByLabel("Contraseña").fill(password);
  await page.getByRole("button", { name: "Entrar" }).click();
}

export async function loggedIn(page: Page) {
  await login(page);
  await expect(page.getByRole("heading", { name: "Panel" })).toBeVisible();
}
