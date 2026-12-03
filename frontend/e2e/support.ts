import { expect, type Locator, type Page } from "@playwright/test";

export const DEMO_PASSWORD = process.env.E2E_DEMO_PASSWORD ?? "Findly@2026!";

/** Faz login pela UI e espera sair da página de login. */
export async function loginAs(page: Page, email: string) {
  await page.goto("/login");
  await page.locator("#email").fill(email);
  await page.locator("#senha").fill(DEMO_PASSWORD);
  await page.getByRole("button", { name: "Entrar", exact: true }).click();

  await expect(page).not.toHaveURL(/\/login$/, { timeout: 30_000 });
}

/** Card do item pelo título, dentro do mural. */
export function itemCard(page: Page, title: string): Locator {
  return page.locator("article").filter({ hasText: title });
}

/** Abre o mural de achados ou de perdidos. */
export async function openWall(page: Page, kind: "found" | "lost" = "found") {
  await page.goto(`/itens-perdidos?tipo=${kind}`);

  await expect(
    page.getByRole("heading", { name: "Mural de achados e perdidos" })
  ).toBeVisible();
}
