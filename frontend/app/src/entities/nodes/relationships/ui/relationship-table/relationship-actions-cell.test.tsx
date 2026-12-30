import { afterAll, beforeAll, describe, expect, it } from "vitest";

import { store } from "@/shared/stores";

import type { Permission } from "@/entities/permission/domain/model/permission";
import { getPermission } from "@/entities/permission/domain/rules/get-permission";
import { nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { render } from "../../../../../../tests/components/render";
import { generateNodePermissionData } from "../../../../../../tests/fake/permission";
import {
  generateNodeSchema,
  generateRelationshipSchema,
} from "../../../../../../tests/fake/schema";
import { RelationshipActionsCell } from "./relationship-actions-cell";

const deviceSchema = generateNodeSchema({
  kind: "TestDevice",
  relationships: [
    generateRelationshipSchema({
      name: "tags",
      peer: "TestTag",
      cardinality: "many",
      optional: true,
      direction: "bidirectional",
    }),
  ],
});

const tagSchema = generateNodeSchema({
  kind: "TestTag",
  relationships: [
    generateRelationshipSchema({
      name: "devices",
      peer: "TestDevice",
      cardinality: "many",
      optional: true,
      direction: "bidirectional",
    }),
  ],
});

const initialNodeSchemas = store.get(nodeSchemasAtom);

beforeAll(() => {
  store.set(nodeSchemasAtom, [deviceSchema, tagSchema]);
});

afterAll(() => {
  store.set(nodeSchemasAtom, initialNodeSchemas);
});

async function openMenu(permission: Permission) {
  const component = await render(
    <RelationshipActionsCell
      parentId="device-1"
      parentKind="TestDevice"
      permission={permission}
      relationshipId="tag-1"
      relationshipKind="TestTag"
      relationshipLabel="blue"
      relationshipName="tags"
      relationshipsCount={2}
    />
  );
  await component.getByTestId("actions-cell-blue").click();
  return component;
}

describe("RelationshipActionsCell", () => {
  it("refuses dissociating a peer when the user cannot change this relationship of the node", async () => {
    // WHEN
    const component = await openMenu(
      getPermission(undefined, {
        node: generateNodePermissionData({ fields: [{ field: "tags", update: "DENY" }] }),
      })
    );

    // THEN
    await expect
      .element(component.getByRole("menuitem", { name: "Dissociate" }))
      .toHaveAttribute("aria-disabled", "true");
  });

  it("lets the user dissociate a peer from a relationship of the node they can change", async () => {
    // WHEN
    const component = await openMenu(
      getPermission(undefined, {
        node: generateNodePermissionData({
          update: "DENY",
          fields: [{ field: "tags", update: "ALLOW" }],
        }),
      })
    );

    // THEN
    await expect
      .element(component.getByRole("menuitem", { name: "Dissociate" }))
      .not.toHaveAttribute("aria-disabled");
  });
});
