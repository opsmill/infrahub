import { afterEach, describe, expect, test, vi } from "vitest";

import { AuthContext } from "@/entities/authentication/ui/auth-provider";
import type { ColumnSurface } from "@/entities/nodes/columns/domain/model/column-surface";
import {
  OBJECT_COLUMN_SURFACE,
  RELATIONSHIP_COLUMN_SURFACE,
} from "@/entities/nodes/columns/domain/rules/column-surfaces";
import type { NodeCore, NodeObject } from "@/entities/nodes/object/domain/model/node";
import { exportObjects } from "@/entities/nodes/object/domain/use-cases/export-objects";
import { ObjectTableContext } from "@/entities/nodes/object/ui/object-table/object-table-context";
import { PERMISSION_ALLOW_ALL } from "@/entities/permission/domain/model/permission";

import { render } from "../../../../../../../tests/components/render";
import { generateNodeSchema } from "../../../../../../../tests/fake/schema";
import { ObjectTableToolbar } from "./object-table-toolbar";

vi.mock("@/entities/nodes/object/domain/use-cases/export-objects");

const schema = generateNodeSchema();

const selectedRows: NodeCore[] = [
  { id: "obj-1", display_label: "Object 1", __typename: "TestType" },
  { id: "obj-2", display_label: "Object 2", __typename: "TestType" },
];

const renderSignedInToolbar = (columnSurface: ColumnSurface = OBJECT_COLUMN_SURFACE) =>
  render(
    <AuthContext
      value={{ accessToken: "token", isAuthenticated: true, setToken: vi.fn(), user: null }}
    >
      <ObjectTableContext
        value={{
          filters: [],
          setFilters: vi.fn(),
          baseSchema: schema,
          selectedSchema: schema,
          permission: PERMISSION_ALLOW_ALL,
          columnSurface,
          supportsColumnVisibility: false,
        }}
      >
        <ObjectTableToolbar selectedRows={selectedRows} onClose={vi.fn()} />
      </ObjectTableContext>
    </AuthContext>
  );

describe("ObjectTableToolbar Component", () => {
  const mockNodeObjects = [
    { id: "obj-1", display_label: "Object 1", __typename: "TestType" },
    { id: "obj-2", display_label: "Object 2", __typename: "TestType" },
  ] as NodeObject[];

  const mockOnClose = vi.fn();

  test("renders correctly with selected rows", async () => {
    // GIVEN
    const component = await render(
      <ObjectTableContext
        value={{
          filters: [],
          setFilters: vi.fn(),
          baseSchema: schema,
          selectedSchema: schema,
          permission: PERMISSION_ALLOW_ALL,
          columnSurface: OBJECT_COLUMN_SURFACE,
          supportsColumnVisibility: false,
        }}
      >
        <ObjectTableToolbar selectedRows={mockNodeObjects} onClose={mockOnClose} />
      </ObjectTableContext>
    );

    // THEN
    await expect.element(component.getByRole("button", { name: "2 selected" })).toBeVisible();
    await expect.element(component.getByRole("button", { name: "Add to groups" })).toBeVisible();
  });

  test("calls onClose when close button is clicked", async () => {
    // GIVEN
    const component = await render(
      <ObjectTableContext
        value={{
          filters: [],
          setFilters: vi.fn(),
          baseSchema: schema,
          selectedSchema: schema,
          permission: PERMISSION_ALLOW_ALL,
          columnSurface: OBJECT_COLUMN_SURFACE,
          supportsColumnVisibility: false,
        }}
      >
        <ObjectTableToolbar selectedRows={mockNodeObjects} onClose={mockOnClose} />
      </ObjectTableContext>
    );

    // WHEN
    await component.getByRole("button", { name: "2 selected" }).click({ force: true });

    // THEN
    expect(mockOnClose).toHaveBeenCalledTimes(1);
  });

  describe("export", () => {
    afterEach(() => {
      vi.mocked(exportObjects).mockReset();
    });

    test("offers an Export action for the selected rows", async () => {
      // GIVEN
      const columnSurface = OBJECT_COLUMN_SURFACE;

      // WHEN
      const component = await renderSignedInToolbar(columnSurface);

      // THEN
      await expect
        .element(
          component
            .getByTestId("object-table-toolbar")
            .getByRole("button", { name: "Export", exact: true })
        )
        .toBeVisible();
    });

    test("offers no Export action on a relationship tab", async () => {
      // GIVEN
      const columnSurface = RELATIONSHIP_COLUMN_SURFACE;

      // WHEN
      const component = await renderSignedInToolbar(columnSurface);

      // THEN
      await expect
        .element(component.getByRole("button", { name: "Export", exact: true }))
        .not.toBeInTheDocument();
    });

    test("opens the dialog for the selected nodes", async () => {
      // GIVEN
      const component = await renderSignedInToolbar();

      // WHEN
      await component.getByRole("button", { name: "Export", exact: true }).click();

      // THEN
      await expect
        .element(component.getByRole("dialog", { name: "Export selected nodes to CSV" }))
        .toBeVisible();
    });

    test("exports the selected nodes by their IDs", async () => {
      // GIVEN
      vi.mocked(exportObjects).mockResolvedValue({ status: "empty" });
      const component = await renderSignedInToolbar();
      await component.getByRole("button", { name: "Export", exact: true }).click();
      const dialog = component.getByRole("dialog", { name: "Export selected nodes to CSV" });

      // WHEN
      await dialog.getByRole("button", { name: "Export", exact: true }).click();

      // THEN
      await vi.waitFor(() =>
        expect(exportObjects).toHaveBeenCalledWith(
          expect.objectContaining({ ids: ["obj-1", "obj-2"] })
        )
      );
    });
  });
});
