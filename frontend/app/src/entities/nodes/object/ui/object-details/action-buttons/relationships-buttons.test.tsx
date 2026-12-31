import { afterAll, beforeAll, beforeEach, describe, expect, test, vi } from "vitest";

import { store } from "@/shared/stores";

import type { NodeObject } from "@/entities/nodes/object/domain/model/node";
import type { NodePermissionData, Permission } from "@/entities/permission/domain/model/permission";
import { getPermission } from "@/entities/permission/domain/rules/get-permission";
import { getObjectPermissions } from "@/entities/permission/domain/use-cases/get-object-permissions";
import { genericSchemasAtom, nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { renderOnWorkingBranch as render } from "../../../../../../../tests/components/render";
import { initPointerTracking } from "../../../../../../../tests/components/utils";
import {
  generateNodePermissionData,
  generatePermission,
} from "../../../../../../../tests/fake/permission";
import {
  generateNodeSchema,
  generateRelationshipSchema,
} from "../../../../../../../tests/fake/schema";
import { RelationshipsButtons } from "./relationships-buttons";

vi.mock("@/entities/permission/domain/use-cases/get-object-permissions");
vi.mock("@/entities/nodes/object/ui/object-details/action-buttons/add-relationship-form", () => ({
  AddRelationshipForm: ({ relationshipSchema }: { relationshipSchema: { name: string } }) => (
    <div>Add relationship form for {relationshipSchema.name}</div>
  ),
}));

describe("RelationshipsButtons", () => {
  const deviceSchema = generateNodeSchema({
    kind: "TestDevice",
    name: "Device",
    label: "Device",
    relationships: [
      generateRelationshipSchema({
        name: "interfaces",
        label: "Interfaces",
        peer: "TestInterface",
        kind: "Component",
        cardinality: "many",
      }),
    ],
  });

  const objectDetailsData = {
    id: "device-1",
    __typename: "TestDevice",
    display_label: "atl1-edge",
  } as unknown as NodeObject;

  const interfaceSchema = generateNodeSchema({
    kind: "TestInterface",
    relationships: [
      generateRelationshipSchema({
        name: "device",
        kind: "Parent",
        peer: "TestDevice",
        optional: false,
      }),
    ],
  });

  const permission = generatePermission();

  const permissionForNode = (node: Partial<NodePermissionData>): Permission =>
    getPermission(undefined, { node: generateNodePermissionData(node) });

  const renderButtons = async (buttonsPermission: Permission) => {
    const component = await render(
      <RelationshipsButtons
        permission={buttonsPermission}
        schema={deviceSchema}
        objectDetailsData={objectDetailsData}
        relationshipName="interfaces"
      />
    );
    await initPointerTracking(component.locator);
    return component;
  };

  const initialNodeSchemas = store.get(nodeSchemasAtom);

  beforeAll(() => {
    store.set(nodeSchemasAtom, [deviceSchema]);
  });

  afterAll(() => {
    store.set(nodeSchemasAtom, initialNodeSchemas);
  });

  beforeEach(() => {
    vi.mocked(getObjectPermissions).mockReset();
    store.set(genericSchemasAtom, []);
    store.set(nodeSchemasAtom, [deviceSchema]);
  });

  test("opens the add form of the selected relationship in a drawer", async () => {
    // GIVEN
    const component = await render(
      <RelationshipsButtons
        permission={permission}
        schema={deviceSchema}
        objectDetailsData={objectDetailsData}
        relationshipName="interfaces"
      />
    );

    // WHEN
    await component.getByRole("button", { name: "Add Interfaces" }).click();
    expect(getObjectPermissions).not.toHaveBeenCalled();

    // THEN
    await expect.element(component.getByText("Add relationship form for interfaces")).toBeVisible();
  });

  test("explains that the user cannot add peers to this relationship of the node", async () => {
    // GIVEN
    const component = await renderButtons(
      permissionForNode({ fields: [{ field: "interfaces", update: "DENY" }] })
    );

    // WHEN
    await component.getByRole("button", { name: "Add Interfaces" }).hover();

    // THEN
    await expect
      .element(component.getByRole("button", { name: "Add Interfaces" }))
      .toHaveAttribute("aria-disabled", "true");
    await expect
      .element(
        component.getByRole("tooltip", { name: "You don't have permission to update this object." })
      )
      .toBeVisible();
  });

  test("lets the user add peers to a relationship of the node they can change", async () => {
    // WHEN
    const component = await renderButtons(
      permissionForNode({ update: "DENY", fields: [{ field: "interfaces", update: "ALLOW" }] })
    );

    // THEN
    await expect
      .element(component.getByRole("button", { name: "Add Interfaces" }))
      .not.toHaveAttribute("aria-disabled");
  });

  test("follows the create decision when adding creates a new child of the node", async () => {
    // GIVEN
    store.set(nodeSchemasAtom, [deviceSchema, interfaceSchema]);

    vi.mocked(getObjectPermissions).mockResolvedValue(generatePermission({ create: true }));
    // WHEN
    const component = await renderButtons({
      ...permissionForNode({ fields: [{ field: "interfaces", update: "DENY" }] }),
      create: generatePermission({ create: false }).create,
    });

    // THEN
    await expect
      .element(component.getByRole("button", { name: "Add Interfaces" }))
      .not.toHaveAttribute("aria-disabled");
  });

  test("refuses adding a new child of the node when the user cannot create it", async () => {
    // GIVEN
    store.set(nodeSchemasAtom, [deviceSchema, interfaceSchema]);

    // WHEN
    vi.mocked(getObjectPermissions).mockResolvedValue(generatePermission({ create: false }));
    const component = await renderButtons(generatePermission({ create: true }));
    expect(getObjectPermissions).toHaveBeenCalledWith(
      expect.objectContaining({ kind: "TestInterface" })
    );
    await component.getByRole("button", { name: "Add Interfaces" }).hover();
    await expect.element(component.getByRole("tooltip")).toHaveTextContent("Create not allowed");

    // THEN
    await expect
      .element(component.getByRole("button", { name: "Add Interfaces" }))
      .toHaveAttribute("aria-disabled", "true");
  });
});
