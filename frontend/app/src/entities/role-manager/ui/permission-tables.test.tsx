import type React from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { cleanup } from "vitest-browser-react";

import { queryClient } from "@/shared/api/rest/client";

import { OBJECT_COLUMN_SURFACE } from "@/entities/nodes/columns/domain/rules/column-surfaces";
import type { NodeObject } from "@/entities/nodes/object/domain/model/node";
import { getAttributesVisibleInListView } from "@/entities/nodes/object/domain/rules/get-attributes-visible-in-list-view";
import { getObjects } from "@/entities/nodes/object/domain/use-cases/get-objects";
import { getObjectsCount } from "@/entities/nodes/object/domain/use-cases/get-objects-count";
import { ObjectTable } from "@/entities/nodes/object/ui/object-table/object-table";
import { ObjectTableContext } from "@/entities/nodes/object/ui/object-table/object-table-context";
import {
  OBJECT_PERMISSION_TABLE_ATTRIBUTES,
  OBJECT_PERMISSION_TABLE_RELATIONSHIPS,
} from "@/entities/role-manager/domain/model/role-manager-table-fields";
import { RoleManagerObjectTable } from "@/entities/role-manager/ui/role-manager-object-table";

import {
  openPage,
  passTime,
  useMovableClock,
} from "../../../../tests/components/application-query-client";
import { generateEnterpriseObjectPermissionSchema } from "../../../../tests/fake/object-permission";
import { generatePermission } from "../../../../tests/fake/permission";

vi.mock("@/entities/nodes/object/domain/use-cases/get-objects");
vi.mock("@/entities/nodes/object/domain/use-cases/get-objects-count");

const schema = generateEnterpriseObjectPermissionSchema();

const STORED_VALUES: Record<string, string | number> = {
  namespace: "Infra",
  name: "Device",
  action: "update",
  decision: 6,
  applies_to: "all_objects",
};

const openTable = (table: React.ReactElement) =>
  openPage(
    <ObjectTableContext
      value={{
        baseSchema: schema,
        supportsColumnVisibility: true,
        selectedSchema: schema,
        filters: [],
        setFilters: vi.fn(),
        permission: generatePermission(),
        columnSurface: OBJECT_COLUMN_SURFACE,
      }}
    >
      {table}
    </ObjectTableContext>
  );

beforeEach(() => {
  useMovableClock();
  vi.mocked(getObjectsCount).mockResolvedValue(1);
  vi.mocked(getObjects).mockImplementation(
    async ({ schema, getAttributesVisible = getAttributesVisibleInListView }) => {
      const requested = getAttributesVisible(schema.attributes ?? []).map(({ name }) => [
        name,
        { value: STORED_VALUES[name] },
      ]);
      const row: NodeObject = {
        id: "permission-1",
        __typename: "CoreObjectPermission",
        display_label: "permission-1",
        roles: { edges: [] },
        ...Object.fromEntries(requested),
      };
      return [row];
    }
  );
});

afterEach(async () => {
  await cleanup();
  queryClient.clear();
  vi.useRealTimers();
  vi.resetAllMocks();
});

test("the object list shows the namespace of a permission right after a visit to role management, which does not request it", async () => {
  // GIVEN
  const roleManagement = await openTable(
    <RoleManagerObjectTable
      attributeNames={OBJECT_PERMISSION_TABLE_ATTRIBUTES}
      relationshipNames={OBJECT_PERMISSION_TABLE_RELATIONSHIPS}
    />
  );
  await expect.element(roleManagement.getByRole("link", { name: "permission-1" })).toBeVisible();
  await roleManagement.unmount();
  passTime(5);

  // WHEN
  const objectList = await openTable(<ObjectTable />);

  // THEN
  await expect.element(objectList.getByText("Infra", { exact: true })).toBeVisible();
});
