import { expect, test } from "@playwright/test";

import { itemCard, loginAs, openWall } from "./support";

test.describe("mural de perdidos: local protegido", () => {
  test("usuário não relacionado vê fallback de local, mas mantém a descrição", async ({
    page,
  }) => {
    // demo não é dono do alerta "Guarda-chuva azul" (dono: reivindicante).
    await loginAs(page, "demo@findly.local");
    await openWall(page, "lost");

    const card = itemCard(page, "Guarda-chuva azul");
    await expect(card).toBeVisible();
    await expect(
      card.getByText("Local exato visível apenas para o dono", { exact: true })
    ).toBeVisible();
    await expect(card).not.toContainText("Biblioteca Central");
    await expect(card).toContainText("Guarda-chuva azul de cabo comprido");
  });

  test("dono vê o local completo do próprio alerta", async ({ page }) => {
    await loginAs(page, "reivindicante@findly.local");
    await openWall(page, "lost");

    const card = itemCard(page, "Guarda-chuva azul");
    await expect(card).toBeVisible();
    await expect(card).toContainText("Biblioteca Central");
  });

  test("operador vê o local completo no mural", async ({ page }) => {
    await loginAs(page, "operador@findly.local");
    await openWall(page, "lost");

    const card = itemCard(page, "Guarda-chuva azul");
    await expect(card).toBeVisible();
    await expect(card).toContainText("Biblioteca Central");
  });
});
