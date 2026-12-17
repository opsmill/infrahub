import { beforeEach, describe, expect, it } from "vitest";
import { userEvent } from "vitest/browser";

import { store } from "@/shared/stores";

import type {
  NodeObjectWithMetadata,
  NodeRelationshipManyWithMetadata,
  NodeRelationshipOneWithMetadata,
} from "@/entities/nodes/object/domain/model/node";
import type { Permission } from "@/entities/permission/domain/model/permission";
import type { RelationshipSchema } from "@/entities/schema/domain/model/schema";
import { nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { render } from "../../../../../../../tests/components/render";
import { visibleOpacity } from "../../../../../../../tests/components/utils";
import {
  generateNodeSchema,
  generateRelationshipSchema,
} from "../../../../../../../tests/fake/schema";
import { ObjectRelationshipRow } from "./object-relationship-row";

describe("ObjectRelationshipRow", () => {
  const relatedNodeSchema = generateNodeSchema({
    kind: "TestPeer",
    name: "Peer",
    namespace: "Test",
    display_labels: ["name__value"],
  });

  const objectData: NodeObjectWithMetadata = {
    id: "device-1",
    display_label: "atl1-core1",
    __typename: "TestDevice",
  };

  const allowedPermission: Permission = {
    view: { isAllowed: true },
    create: { isAllowed: true },
    update: { isAllowed: true },
    delete: { isAllowed: true },
  };

  const deniedPermission: Permission = {
    view: { isAllowed: true },
    create: { isAllowed: true },
    update: { isAllowed: false, message: "You do not have permission to update" },
    delete: { isAllowed: true },
  };

  beforeEach(() => {
    store.set(nodeSchemasAtom, [relatedNodeSchema]);
  });

  describe("Cardinality one", () => {
    const relationshipSchemaOne: RelationshipSchema = generateRelationshipSchema({
      name: "device",
      label: "Device",
      peer: "TestPeer",
      cardinality: "one",
      read_only: false,
    });

    const relationshipDataWithNode: NodeRelationshipOneWithMetadata = {
      node: {
        id: "node-123",
        display_label: "My Device",
        __typename: "TestPeer",
      },
      properties: {
        is_protected: false,
        updated_at: "2024-01-01T00:00:00Z",
        source: null,
        owner: null,
      },
    };

    const relationshipDataWithoutNode: NodeRelationshipOneWithMetadata = {
      node: null,
      properties: {
        is_protected: false,
        updated_at: "2024-01-01T00:00:00Z",
        source: null,
        owner: null,
      },
    };

    it("renders relationship label and link to related node", async () => {
      // GIVEN
      const component = await render(
        <ObjectRelationshipRow
          objectData={objectData}
          relationshipSchema={relationshipSchemaOne}
          relationshipData={relationshipDataWithNode}
          permission={allowedPermission}
        />
      );

      // THEN
      await expect.element(component.getByText("Device", { exact: true })).toBeVisible();
      const link = component.getByRole("link", { name: "My Device" });
      await expect.element(link).toBeVisible();
      await expect.element(link).toHaveAttribute("href", "/objects/TestPeer/node-123");
    });

    it('renders "-" when node is null', async () => {
      // GIVEN
      const component = await render(
        <ObjectRelationshipRow
          objectData={objectData}
          relationshipSchema={relationshipSchemaOne}
          relationshipData={relationshipDataWithoutNode}
          permission={allowedPermission}
        />
      );

      // THEN
      await expect.element(component.getByText("Device", { exact: true })).toBeVisible();
      await expect.element(component.getByText("-")).toBeVisible();
    });

    it("lets a user who can update the object edit the metadata of the relationship", async () => {
      // GIVEN
      const component = await render(
        <ObjectRelationshipRow
          objectData={objectData}
          relationshipSchema={relationshipSchemaOne}
          relationshipData={relationshipDataWithNode}
          permission={allowedPermission}
        />
      );

      // WHEN - click the metadata button to open the tooltip
      await component.getByRole("button", { name: "View metadata" }).click();

      // THEN
      const editButton = component.getByRole("button", { name: "Edit metadata" });
      await expect.element(editButton).toBeVisible();
      await expect.element(editButton).toBeEnabled();
    });

    it("does not let a user who cannot update the object edit the metadata of the relationship", async () => {
      // GIVEN
      const component = await render(
        <ObjectRelationshipRow
          objectData={objectData}
          relationshipSchema={relationshipSchemaOne}
          relationshipData={relationshipDataWithNode}
          permission={deniedPermission}
        />
      );

      // WHEN - click the metadata button to open the tooltip
      await component.getByRole("button", { name: "View metadata" }).click();

      // THEN
      const editButton = component.getByRole("button", { name: "Edit metadata" });
      await expect.element(editButton).toBeVisible();
      await expect.element(editButton).toBeDisabled();
    });

    it("shows lock icon when relationship is protected", async () => {
      // GIVEN
      const protectedRelationshipData: NodeRelationshipOneWithMetadata = {
        ...relationshipDataWithNode,
        properties: {
          ...relationshipDataWithNode.properties,
          is_protected: true,
        },
      };
      const component = await render(
        <ObjectRelationshipRow
          objectData={objectData}
          relationshipSchema={relationshipSchemaOne}
          relationshipData={protectedRelationshipData}
          permission={allowedPermission}
        />
      );

      // THEN - LockClosedIcon renders as an SVG element
      const lockIcon = component.container.querySelector("svg");
      expect(lockIcon).not.toBeNull();
    });

    it("keeps the metadata icon visible while its details are open", async () => {
      // GIVEN
      const component = await render(
        <ObjectRelationshipRow
          objectData={objectData}
          relationshipSchema={relationshipSchemaOne}
          relationshipData={relationshipDataWithNode}
          permission={allowedPermission}
        />
      );
      const metadataButton = component.getByRole("button", { name: "View metadata" });

      // WHEN
      await metadataButton.click();

      // THEN
      await expect.element(component.getByTestId("metadata-tooltip")).toBeVisible();
      const metadataIcon = metadataButton.element().querySelector("iconify-icon");
      await expect.poll(() => visibleOpacity(metadataIcon)).toBe(1);
    });
  });

  describe("Cardinality many", () => {
    const relationshipSchemaMany: RelationshipSchema = generateRelationshipSchema({
      name: "tags",
      label: "Tags",
      peer: "TestPeer",
      cardinality: "many",
      read_only: false,
    });

    const relationshipDataEmpty: NodeRelationshipManyWithMetadata = {
      edges: [],
    };

    const relationshipDataWithEdges: NodeRelationshipManyWithMetadata = {
      edges: [
        {
          node: {
            id: "tag-1",
            display_label: "Tag One",
            __typename: "TestPeer",
          },
          properties: {
            is_protected: false,
            updated_at: "2024-01-01T00:00:00Z",
            source: null,
            owner: null,
          },
        },
        {
          node: {
            id: "tag-2",
            display_label: "Tag Two",
            __typename: "TestPeer",
          },
          properties: {
            is_protected: true,
            updated_at: "2024-01-02T00:00:00Z",
            source: null,
            owner: null,
          },
        },
      ],
    };

    it('renders "-" when edges is empty', async () => {
      // GIVEN
      const component = await render(
        <ObjectRelationshipRow
          objectData={objectData}
          relationshipSchema={relationshipSchemaMany}
          relationshipData={relationshipDataEmpty}
          permission={allowedPermission}
        />
      );

      // THEN
      await expect.element(component.getByText("Tags")).toBeVisible();
      await expect.element(component.getByText("-")).toBeVisible();
    });

    it("renders multiple related node links when edges exist", async () => {
      // GIVEN
      const component = await render(
        <ObjectRelationshipRow
          objectData={objectData}
          relationshipSchema={relationshipSchemaMany}
          relationshipData={relationshipDataWithEdges}
          permission={allowedPermission}
        />
      );

      // THEN
      await expect.element(component.getByText("Tags")).toBeVisible();

      const linkOne = component.getByRole("link", { name: "Tag One" });
      await expect.element(linkOne).toBeVisible();
      await expect.element(linkOne).toHaveAttribute("href", "/objects/TestPeer/tag-1");

      const linkTwo = component.getByRole("link", { name: "Tag Two" });
      await expect.element(linkTwo).toBeVisible();
      await expect.element(linkTwo).toHaveAttribute("href", "/objects/TestPeer/tag-2");
    });

    it("shows only the metadata icon of the hovered related node", async () => {
      // GIVEN
      const component = await render(
        <ObjectRelationshipRow
          objectData={objectData}
          relationshipSchema={relationshipSchemaMany}
          relationshipData={relationshipDataWithEdges}
          permission={allowedPermission}
        />
      );
      const item = component.getByRole("link", { name: "Tag One" }).element().parentElement;
      if (!item) throw new Error("Missing related node item");
      const icons = component.container.querySelectorAll(
        '[data-testid="view-metadata-button"] iconify-icon'
      );
      const opacities = () => Array.from(icons, visibleOpacity);

      // WHEN
      await userEvent.hover(item, { position: { x: item.clientWidth - 5, y: 5 } });

      // THEN
      await expect.poll(opacities).toEqual([1, 0]);
    });
  });
});
