import { afterEach, describe, expect, test, vi } from "vitest";

import { getAppInfo } from "@/entities/config/domain/use-cases/get-app-info";
import { ConfigContext } from "@/entities/config/ui/config-provider";

import { render } from "../../tests/components/render";
import { generateConfig } from "../../tests/fake/config";
import { generateEvaluation } from "../../tests/fake/license";
import { Component } from "./license";

vi.mock("@/entities/config/domain/use-cases/get-app-info");

const DEPLOYMENT_ID = "1f0a6c3e-2b4d-4e8f-9a1b-7c5d3e2f1a0b";

async function renderPage(installationType: string) {
  vi.mocked(getAppInfo).mockResolvedValue({
    version: "1.13.0",
    deployment_id: DEPLOYMENT_ID,
    storage_encryption_enabled: false,
    license: generateEvaluation(),
  });
  return render(
    <ConfigContext value={generateConfig({ installation_type: installationType })}>
      <Component />
    </ConfigContext>
  );
}

afterEach(() => {
  vi.clearAllMocks();
});

describe("LicensePage", () => {
  test("shows the Apache license, what Infrahub Enterprise adds and how to contact OpsMill on Community", async () => {
    // WHEN
    const component = await renderPage("community");

    // THEN
    await expect
      .element(component.getByRole("heading", { name: "License", exact: true }))
      .toBeVisible();
    expect(component.getByRole("link", { name: "License agreement" }).query()).toBeNull();
    await expect.element(component.getByText(/available under the/)).toBeVisible();
    await expect
      .element(component.getByText(/Neo4j Community Edition, is available under the GNU General/))
      .toBeVisible();
    await expect
      .element(component.getByRole("link", { name: "Apache License 2.0" }))
      .toHaveAttribute("href", "https://www.apache.org/licenses/LICENSE-2.0");
    await expect
      .element(component.getByRole("heading", { name: "Included in Infrahub Enterprise" }))
      .toBeVisible();
    await expect
      .element(component.getByRole("link", { name: "Contact us" }))
      .toHaveAttribute("href", "https://opsmill.com/pricing/");
    await expect
      .element(component.getByText("Ask about licensing or about Infrahub Enterprise."))
      .toBeVisible();
    await expect
      .element(component.getByRole("link", { name: "Compare the editions" }))
      .toHaveAttribute("href", "https://docs.infrahub.app/overview/community-vs-enterprise");
    expect(component.getByText(DEPLOYMENT_ID).query()).toBeNull();
  });

  test("shows the license status, the license agreement and what Infrahub Enterprise adds on Enterprise", async () => {
    // WHEN
    const component = await renderPage("enterprise");

    // THEN
    await expect.element(component.getByText(DEPLOYMENT_ID)).toBeVisible();
    await expect.element(component.getByText("Evaluation", { exact: true })).toBeVisible();
    await expect
      .element(component.getByRole("link", { name: "License agreement" }))
      .toHaveAttribute("href", "https://opsmill.com/legal");
    await expect
      .element(component.getByRole("heading", { name: "Included in Infrahub Enterprise" }))
      .toBeVisible();
  });
});
