import { useQuery } from "@tanstack/react-query";
import { beforeEach, describe, expect, test, vi } from "vitest";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { OBJECT_COLUMN_SURFACE } from "@/entities/nodes/columns/domain/rules/column-surfaces";
import type { Filter } from "@/entities/nodes/filters/domain/model/filter";
import { ObjectTableContext } from "@/entities/nodes/object/ui/object-table/object-table-context";
import { useObjectsCount } from "@/entities/nodes/object/ui/queries/get-objects-count.query";
import { PERMISSION_ALLOW_ALL } from "@/entities/permission/domain/model/permission";

import { render } from "../../../../../../tests/components/render";
import { initPointerTracking } from "../../../../../../tests/components/utils";
import { generateNodeSchema } from "../../../../../../tests/fake/schema";
import { ExportObjectsButton } from "./export-objects-button";

vi.mock("@/entities/authentication/ui/auth-provider");
vi.mock("@/entities/nodes/object/ui/queries/get-objects-count.query");

const schema = generateNodeSchema({ kind: "InfraDevice" });

const mockSignedIn = (isAuthenticated: boolean) =>
  vi.mocked(useAuth).mockReturnValue({
    accessToken: isAuthenticated ? "token" : "",
    isAuthenticated,
    setToken: vi.fn(),
    user: null,
  });

const mockCount = (count: number) =>
  vi.mocked(useObjectsCount).mockImplementation(function useObjectsCountStub() {
    return useQuery({ queryKey: ["objects-count", count], queryFn: async () => count });
  });

const renderButton = ({
  filters = [],
  baseFilters = [],
  supportsColumnVisibility = true,
}: {
  filters?: Filter[];
  baseFilters?: Filter[];
  supportsColumnVisibility?: boolean;
} = {}) =>
  render(
    <ObjectTableContext
      value={{
        filters,
        setFilters: vi.fn(),
        baseSchema: schema,
        selectedSchema: schema,
        permission: PERMISSION_ALLOW_ALL,
        columnSurface: OBJECT_COLUMN_SURFACE,
        supportsColumnVisibility,
      }}
    >
      <ExportObjectsButton baseFilters={baseFilters} />
    </ObjectTableContext>
  );

describe("ExportObjectsButton", () => {
  beforeEach(() => {
    vi.mocked(useObjectsCount).mockClear();
  });

  test("renders nothing when the user is not signed in", async () => {
    // GIVEN
    mockSignedIn(false);
    mockCount(3);

    // WHEN
    const component = await renderButton();

    // THEN
    await expect.element(component.getByRole("button", { name: "Export" })).not.toBeInTheDocument();
  });

  test("renders nothing on a table whose columns ignore the column-visibility params", async () => {
    // GIVEN
    mockSignedIn(true);
    mockCount(3);

    // WHEN
    const component = await renderButton({ supportsColumnVisibility: false });

    // THEN
    await expect.element(component.getByRole("button", { name: "Export" })).not.toBeInTheDocument();
  });

  test("is disabled but focusable when no node matches the filters", async () => {
    // GIVEN
    mockSignedIn(true);
    mockCount(0);

    // WHEN
    const component = await renderButton();

    // THEN
    await expect
      .element(component.getByRole("button", { name: "Export" }))
      .toHaveAttribute("aria-disabled", "true");
  });

  test("explains why it is disabled when no node matches the filters", async () => {
    // GIVEN
    mockSignedIn(true);
    mockCount(0);
    const component = await renderButton();
    const button = component.getByRole("button", { name: "Export" });
    await expect.element(button).toHaveAttribute("aria-disabled", "true");
    await initPointerTracking(component.locator);

    // WHEN
    await button.hover();

    // THEN
    await expect
      .element(component.getByRole("tooltip", { name: "No nodes match the filters" }))
      .toBeVisible();
    await initPointerTracking(component.locator);
  });

  test("opens the export dialog when clicked", async () => {
    // GIVEN
    mockSignedIn(true);
    mockCount(3);
    const component = await renderButton();

    // WHEN
    await component.getByRole("button", { name: "Export" }).click();

    // THEN
    await expect.element(component.getByRole("dialog", { name: "Export to CSV" })).toBeVisible();
  });

  test("counts the nodes of the list's fixed scope and the user's filters", async () => {
    // GIVEN
    mockSignedIn(true);
    mockCount(3);
    const baseFilters = [{ name: "parent__ids", value: [{ id: "prefix-1" }] }];
    const filters = [{ name: "name__value", value: "ams1" }];

    // WHEN
    await renderButton({ baseFilters, filters });

    // THEN
    expect(vi.mocked(useObjectsCount)).toHaveBeenCalledWith({
      objectKind: "InfraDevice",
      filters: [...baseFilters, ...filters],
    });
  });
});
