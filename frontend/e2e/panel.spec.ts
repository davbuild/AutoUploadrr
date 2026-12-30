import { expect, test } from "@playwright/test";
import { EMAIL, loggedIn, login } from "./helpers";

test("a wrong password is refused and the right one gets in", async ({ page }) => {
  await login(page, "not-the-password-0");
  await expect(page.getByRole("heading", { name: "AutoUploadrr" })).toBeVisible();
  await expect(page.locator(".error, [role=alert]").first()).toBeVisible();
  await login(page);
  await expect(page.getByRole("heading", { name: "Panel" })).toBeVisible();
  await expect(page.getByRole("button", { name: EMAIL })).toBeVisible();
});

test("the session survives a reload and ends on logout", async ({ page }) => {
  await loggedIn(page);
  await page.reload();
  await expect(page.getByRole("heading", { name: "Panel" })).toBeVisible();
  await page.getByRole("button", { name: /@/ }).click();   // the user menu is named after the email
  await page.getByRole("button", { name: "Salir" }).click();
  await expect(page.getByRole("button", { name: "Entrar" })).toBeVisible();
  await page.reload();
  await expect(page.getByRole("button", { name: "Entrar" })).toBeVisible();
});

test("the main sections open from the menu", async ({ page }) => {
  await loggedIn(page);
  const menu = page.getByRole("navigation", { name: "Principal" });   // the dashboard has its own "Nuevo job" button
  await menu.getByRole("link", { name: "Nuevo job" }).click();
  await expect(page.getByRole("heading", { name: "Nuevo job" })).toBeVisible();
  await menu.getByRole("link", { name: "Usuarios" }).click();
  await expect(page).toHaveURL(/\/users$/);
  await menu.getByRole("link", { name: "Auditoría" }).click();
  await expect(page).toHaveURL(/\/audit$/);
  await menu.getByRole("link", { name: "Ajustes" }).click();
  await expect(page.getByRole("tab").first()).toBeVisible();
});

test("the theme switch changes the page and is remembered", async ({ page }) => {
  await loggedIn(page);
  const before = await page.locator("html").getAttribute("data-theme");
  await page.getByRole("button", { name: /@/ }).click();
  await page.getByRole("button", { name: /Tema (claro|oscuro)/ }).click();
  const after = await page.locator("html").getAttribute("data-theme");
  expect(after).not.toBe(before);
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-theme", after ?? "");
});

test("a new job cannot be created without a tracker to send it to", async ({ page }) => {
  await loggedIn(page);
  await page.goto("/jobs/new");
  await page.getByRole("textbox").first().fill("/media/downloads/Pelicula.2020.1080p.WEB-DL-GRUPO.mkv");
  await expect(page.getByRole("button", { name: "Crear job" })).toBeDisabled();
  await expect(page.getByText("No hay trackers configurados")).toBeVisible();
});

test("the search page asks for the TMDb key when there is none", async ({ page }) => {
  await loggedIn(page);
  await page.getByRole("navigation", { name: "Principal" }).getByRole("link", { name: "Buscar" }).click();
  await page.getByRole("searchbox", { name: "Título" }).fill("matrix");
  await page.getByRole("button", { name: "Buscar" }).click();
  await expect(page.getByText("Configura primero la clave de TMDb")).toBeVisible();
});

test("the API documentation opens for a signed-in person and sends visitors to sign in", async ({ page, context }) => {
  await page.goto("/api/docs");
  await expect(page.getByRole("button", { name: "Entrar" })).toBeVisible();              // not signed in: the panel's sign-in page
  await loggedIn(page);
  await page.goto("/api/docs");
  await expect(page.getByRole("heading", { name: /AutoUploadrr API/ })).toBeVisible();
  await expect(page.locator(".opblock-tag", { hasText: "jobs" })).toBeVisible();
  await context.clearCookies();
});
