import { Route, Routes } from "react-router";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { page } from "vitest/browser";
import { cleanup } from "vitest-browser-react";

import { store } from "@/shared/stores";

import { BreadcrumbResourceManager } from "@/entities/navigation/ui/breadcrumbs/breadcrumb-resource-manager";
import { RESOURCE_GENERIC_KIND } from "@/entities/resource-manager/domain/model/pool";
import { useGetPoolUtilization } from "@/entities/resource-manager/ui/queries/get-pool-utilization.query";
import { genericSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { render } from "../../../../../tests/components/render";
import { generateGenericSchema } from "../../../../../tests/fake/schema";

vi.mock("@/entities/resource-manager/ui/queries/get-pool-utilization.query");
vi.mock("@/entities/navigation/ui/breadcrumbs/breadcrumb-object-details");

const initialGenericSchemas = store.get(genericSchemasAtom);
const initialPath = window.location.pathname;

const resources = ["first", "second"].map((prefix) => ({
  id: prefix,
  display_label: `${prefix} prefix with a display label that is much longer than one row of the list`,
  kind: "IpamIPPrefix",
  weight: 1,
  utilization: 0,
  utilization_branches: 0,
  utilization_default_branch: 0,
}));

describe("BreadcrumbResourceManager", () => {
  beforeEach(() => {
    store.set(genericSchemasAtom, [generateGenericSchema({ kind: RESOURCE_GENERIC_KIND })]);
    window.history.replaceState(null, "", "/resource-manager/pool-id/resources/first");
    vi.mocked(useGetPoolUtilization, { partial: true }).mockReturnValue({
      data: {
        edges: resources.map((node) => ({ node })),
        count: resources.length,
        utilization: 0,
        utilization_branches: 0,
        utilization_default_branch: 0,
      },
      isPending: false,
      error: null,
    });
  });

  afterEach(async () => {
    await cleanup();
    vi.resetAllMocks();
    document.documentElement.style.removeProperty("font-size");
    window.history.replaceState(null, "", initialPath);
    store.set(genericSchemasAtom, initialGenericSchemas);
  });

  test.each([16, 20])(
    "keeps the rows of resources with a long display label apart at a root font size of %i px",
    async (rootFontSize) => {
      // GIVEN
      document.documentElement.style.fontSize = `${rootFontSize}px`;
      const component = await render(
        <Routes>
          <Route
            path="/resource-manager/:resourcePoolId/resources/:resourceId"
            element={<BreadcrumbResourceManager />}
          />
        </Routes>
      );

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
