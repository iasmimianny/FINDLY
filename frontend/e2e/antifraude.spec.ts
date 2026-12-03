import { expect, test } from "@playwright/test";

import { itemCard, loginAs, openWall } from "./support";

test.describe("mural antifraude", () => {
  test("usuário não relacionado vê fallback e não recebe dados sensíveis", async ({
    page,
  }) => {
    await loginAs(page, "reivindicante@findly.local");
    await openWall(page, "found");

    const card = itemCard(page, "Chaves com chaveiro azul");
    await expect(card).toBeVisible();

    await expect(
      card.getByText("Local reservado para verificação", { exact: true })
    ).toBeVisible();

    // O API nem envia os campos; o card não pode conter os valores reais.
    await expect(card).not.toContainText("Biblioteca Central");
    await expect(card).not.toContainText("Molho com");

    await card.getByText("Ver detalhes", { exact: true }).click();
    await expect(
      card.getByText(
        "Descrição reservada para verificação de propriedade.",
        { exact: true }
      )
    ).toBeVisible();
  });

  test("busca pública não indexa local ou descrição ocultos", async ({ page }) => {
    await loginAs(page, "reivindicante@findly.local");
    await openWall(page, "found");

    await expect(itemCard(page, "Chaves com chaveiro azul")).toBeVisible();

    await page.locator("#item-search").fill("Biblioteca");
    await page.getByRole("button", { name: "Buscar", exact: true }).click();

    await expect(
      page.getByRole("heading", { name: "Nenhum registro encontrado" })
    ).toBeVisible();
  });

  test("dono vê os dados completos do próprio achado", async ({ page }) => {
    await loginAs(page, "demo@findly.local");
    await page.goto("/meus-itens?tipo=found&busca=DEMOACHADO");

    const card = itemCard(page, "Carteira de couro preta");
    await expect(card).toBeVisible();
    await expect(card).toContainText("Recepção do Prédio A");

    await card.getByText("Ver detalhes", { exact: true }).click();
    await expect(card).toContainText("Carteira preta com documentos");
  });

  test("operador vê os dados completos no mural", async ({ page }) => {
    await loginAs(page, "operador@findly.local");
    await openWall(page, "found");

    const card = itemCard(page, "Chaves com chaveiro azul");
    await expect(card).toBeVisible();
    await expect(card).toContainText("Biblioteca Central");

    await card.getByText("Ver detalhes", { exact: true }).click();
    await expect(card).toContainText("Molho com três chaves");
  });
});
