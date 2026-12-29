import { Route, Routes } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { page } from "vitest/browser";
import { cleanup } from "vitest-browser-react";

import { store } from "@/shared/stores";

import { RESOURCE_GENERIC_KIND } from "@/entities/resource-manager/domain/model/pool";
import { useGetIpPoolUtilization } from "@/entities/resource-manager/ui/queries/get-ip-pool-utilization.query";
import { genericSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { render } from "../../../../../tests/components/render";
import {
  generateIpPoolResource,
  generateIpPoolUtilization,
} from "../../../../../tests/fake/ip-pool";
import { generateGenericSchema } from "../../../../../tests/fake/schema";
import { BreadcrumbResourceManager } from "./breadcrumb-resource-manager";

vi.mock("@/entities/resource-manager/ui/queries/get-ip-pool-utilization.query", () => ({
  useGetIpPoolUtilization: vi.fn(),
}));

vi.mock("@/entities/navigation/ui/breadcrumbs/breadcrumb-object-details", () => ({
  BreadcrumbObjectDetails: () => null,
}));

const initialGenericSchemas = store.get(genericSchemasAtom);
const initialPath = window.location.pathname;

const utilization = generateIpPoolUtilization();
const [, secondResource] = utilization.resources;

const renderBreadcrumb = (path: string) => {
  window.history.replaceState(null, "", path);

  return render(
    <Routes>
      <Route
        path="/resource-manager/:resourcePoolId/resources/:resourceId"
        element={<BreadcrumbResourceManager />}
      />
    </Routes>
  );
};

describe("BreadcrumbResourceManager", () => {
  afterEach(async () => {
    await cleanup();
    document.documentElement.style.removeProperty("font-size");
    window.history.replaceState(null, "", initialPath);
    vi.resetAllMocks();
    store.set(genericSchemasAtom, initialGenericSchemas);
  });

  it("links the resource prefix selected in the URL", async () => {
    // GIVEN
    store.set(genericSchemasAtom, [generateGenericSchema({ kind: RESOURCE_GENERIC_KIND })]);
    vi.mocked(useGetIpPoolUtilization).mockReturnValue({
      data: utilization,
      error: null,
      isPending: false,
    } as unknown as ReturnType<typeof useGetIpPoolUtilization>);

    // WHEN
    const component = await renderBreadcrumb(
      `/resource-manager/pool-id/resources/${secondResource?.id}`
    );

    // THEN
    await expect
      .element(component.getByRole("link", { name: secondResource?.display_label }))
      .toHaveAttribute("href", `/resource-manager/pool-id/resources/${secondResource?.id}`);
    expect(useGetIpPoolUtilization).toHaveBeenCalledWith("pool-id", { refetchOnMount: false });
  });

  it("keeps the resource prefix link when a refresh fails", async () => {
    // GIVEN
    store.set(genericSchemasAtom, [generateGenericSchema({ kind: RESOURCE_GENERIC_KIND })]);
    vi.mocked(useGetIpPoolUtilization).mockReturnValue({
      data: utilization,
      error: new Error("refresh failed"),
      isPending: false,
    } as unknown as ReturnType<typeof useGetIpPoolUtilization>);

    // WHEN
    const component = await renderBreadcrumb(
      `/resource-manager/pool-id/resources/${secondResource?.id}`
    );

    // THEN
    await expect
      .element(component.getByRole("link", { name: secondResource?.display_label }))
      .toHaveAttribute("href", `/resource-manager/pool-id/resources/${secondResource?.id}`);
  });

  it.each([16, 20])(
    "keeps the rows of resources with a long display label apart at a root font size of %i px",
    async (rootFontSize) => {
      // GIVEN
      document.documentElement.style.fontSize = `${rootFontSize}px`;
      store.set(genericSchemasAtom, [generateGenericSchema({ kind: RESOURCE_GENERIC_KIND })]);
      vi.mocked(useGetIpPoolUtilization, { partial: true }).mockReturnValue({
        data: generateIpPoolUtilization({
          resources: ["first", "second"].map((prefix) =>
            generateIpPoolResource({
              id: prefix,
              display_label: `${prefix} prefix with a display label that is much longer than one row of the list`,
            })
          ),
        }),
        error: null,
        isPending: false,
      });
      const component = await renderBreadcrumb("/resource-manager/pool-id/resources/first");

      // WHEN
      await component.getByRole("button", { name: "Select a different resource" }).click();

      // THEN
      const firstRow = page.getByRole("option", { name: "first prefix" });
      const secondRow = page.getByRole("option", { name: "second prefix" });
      await expect
        .poll(
          () =>
            secondRow.element().getBoundingClientRect().top -
            firstRow.element().getBoundingClientRect().bottom
        )
        .toBeGreaterThanOrEqual(0);
    }
  );
});
