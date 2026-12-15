import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { cleanup } from "vitest-browser-react";

import { store } from "@/shared/stores";

import type { NodeFieldsWithMetadata } from "@/entities/nodes/object/domain/model/node";
import { createObject } from "@/entities/nodes/object/domain/use-cases/create-object";
import { getObject } from "@/entities/nodes/object/domain/use-cases/get-object";
import { updateObject } from "@/entities/nodes/object/domain/use-cases/update-object";
import { getRelationships } from "@/entities/nodes/relationships/domain/use-cases/get-relationships";
import { genericSchemasAtom, nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { render } from "../../../../tests/components/render";
import {
  generateNodeAttributeWithMetadata,
  generateRelationshipNode,
  generateRelationshipNodeWithMetadata,
} from "../../../../tests/fake/node";
import {
  generateAttributeSchema,
  generateNodeSchema,
  generateRelationshipSchema,
} from "../../../../tests/fake/schema";
import { NodeRelationshipMatchForm } from "./node-relationship-match-form";

vi.mock("@/entities/nodes/object/domain/use-cases/create-object");
vi.mock("@/entities/nodes/object/domain/use-cases/get-object");
vi.mock("@/entities/nodes/object/domain/use-cases/update-object");
vi.mock("@/entities/nodes/relationships/domain/use-cases/get-relationships");

const relationshipMatchSchema = generateNodeSchema({
  kind: "CoreNodeTriggerRelationshipMatch",
  name: "NodeTriggerRelationshipMatch",
  namespace: "Core",
  label: "Node Trigger Relationship Match",
  attributes: [
    generateAttributeSchema({
      name: "relationship_name",
      label: "Relationship Name",
      kind: "Text",
      optional: false,
    }),
    generateAttributeSchema({
      name: "modification_type",
      label: "Modification Type",
      kind: "Dropdown",
      optional: false,
      default_value: "added",
      choices: [
        { name: "added", label: "Added" },
        { name: "removed", label: "Removed" },
        { name: "updated", label: "Updated" },
      ],
    }),
    generateAttributeSchema({ name: "peer", label: "Peer", kind: "Text", optional: true }),
  ],
  relationships: [
    generateRelationshipSchema({
      name: "trigger",
      label: "Trigger",
      peer: "CoreNodeTriggerRule",
      kind: "Parent",
      cardinality: "one",
      optional: false,
    }),
  ],
});

const triggerRuleSchema = generateNodeSchema({
  kind: "CoreNodeTriggerRule",
  name: "NodeTriggerRule",
  namespace: "Core",
  label: "Node Trigger Rule",
});

const deviceSchema = generateNodeSchema({
  kind: "InfraDevice",
  name: "Device",
  namespace: "Infra",
  label: "Device",
  relationships: [
    generateRelationshipSchema({
      name: "interfaces",
      label: "Interfaces",
      peer: "InfraInterface",
      cardinality: "many",
    }),
    generateRelationshipSchema({
      name: "location",
      label: "Location",
      peer: "InfraLocation",
      cardinality: "one",
    }),
  ],
});

const interfaceSchema = generateNodeSchema({
  kind: "InfraInterface",
  name: "Interface",
  namespace: "Infra",
  label: "Interface",
});

const deviceChangesRule = generateRelationshipNode({
  id: "rule-device-changes",
  display_label: "Device changes",
  __typename: "CoreNodeTriggerRule",
});

const eth0Interface = generateRelationshipNode({
  id: "interface-eth0",
  display_label: "eth0",
  __typename: "InfraInterface",
});

const savedMatch = {
  id: "match-id",
  display_label: "interfaces added",
  __typename: "CoreNodeTriggerRelationshipMatch",
};

const storedMatch: NodeFieldsWithMetadata = {
  id: "match-id",
  __typename: "CoreNodeTriggerRelationshipMatch",
  display_label: "interfaces added",
  relationship_name: generateNodeAttributeWithMetadata({ value: "interfaces" }),
  modification_type: generateNodeAttributeWithMetadata({ value: "added", is_default: true }),
  peer: generateNodeAttributeWithMetadata({ value: eth0Interface.id }),
  trigger: generateRelationshipNodeWithMetadata({ node: deviceChangesRule }),
};

describe("NodeRelationshipMatchForm", () => {
  beforeEach(() => {
    store.set(nodeSchemasAtom, [
      relationshipMatchSchema,
      triggerRuleSchema,
      deviceSchema,
      interfaceSchema,
    ]);
    store.set(genericSchemasAtom, []);
    vi.mocked(createObject).mockResolvedValue(savedMatch);
    vi.mocked(updateObject).mockResolvedValue(savedMatch);
    vi.mocked(getRelationships).mockImplementation(async ({ peer }) =>
      peer === "InfraInterface" ? [eth0Interface] : [deviceChangesRule]
    );
    vi.mocked(getObject).mockImplementation(async ({ objectId }) => {
      if (objectId === deviceChangesRule.id) {
        return {
          ...deviceChangesRule,
          node_kind: generateNodeAttributeWithMetadata({ value: "InfraDevice" }),
        };
      }
      if (objectId === eth0Interface.id) return eth0Interface;

      throw new Error(`Cannot find node ${objectId}`);
    });
  });

  afterEach(async () => {
    // The form throws when its schema is missing, so it must be unmounted before the schemas are cleared.
    await cleanup();
    store.set(nodeSchemasAtom, []);
    vi.resetAllMocks();
  });

  test("a new match opens on the schema's default modification type", async () => {
    // GIVEN
    const currentObject = undefined;

    // WHEN
    const component = await render(
      <NodeRelationshipMatchForm schema={relationshipMatchSchema} currentObject={currentObject} />
    );

    // THEN
    await expect
      .poll(() => component.getByLabelText("Modification Type").element().textContent?.trim())
      .toBe("Added");
    await expect
      .poll(() => component.getByLabelText("Relationship Name").element().textContent?.trim())
      .toBe("");
  });

  test("an existing match opens with its stored values", async () => {
    // GIVEN
    const currentObject = storedMatch;

    // WHEN
    const component = await render(
      <NodeRelationshipMatchForm
        schema={relationshipMatchSchema}
        currentObject={currentObject}
        isUpdate
      />
    );

    // THEN
    await expect
      .element(component.getByLabelText("Relationship Name"))
      .toHaveTextContent("Interfaces");
    await expect
      .poll(() => component.getByLabelText("Modification Type").element().textContent?.trim())
      .toBe("Added");
    await expect.element(component.getByLabelText("Trigger")).toHaveTextContent("Device changes");
  });

  test("the relationship name lists the relationships of the trigger's node kind", async () => {
    // GIVEN
    const component = await render(<NodeRelationshipMatchForm schema={relationshipMatchSchema} />);
    await component.getByLabelText("Trigger").click();
    await component.getByRole("option", { name: "Device changes" }).click();

    // WHEN
    await component.getByLabelText("Relationship Name").click();

    // THEN
    await expect.element(component.getByRole("option", { name: "Interfaces" })).toBeVisible();
    await expect.element(component.getByRole("option", { name: "Location" })).toBeVisible();
  });

  test("the peer list shows nodes of the chosen relationship's kind", async () => {
    // GIVEN
    const component = await render(<NodeRelationshipMatchForm schema={relationshipMatchSchema} />);
    await component.getByLabelText("Trigger").click();
    await component.getByRole("option", { name: "Device changes" }).click();
    await component.getByLabelText("Relationship Name").click();
    await component.getByRole("option", { name: "Interfaces" }).click();

    // WHEN
    await component.getByLabelText("Peer").click();

    // THEN
    await expect.element(component.getByRole("option", { name: "eth0" })).toBeVisible();
    expect(getRelationships).toHaveBeenCalledWith(
      expect.objectContaining({ peer: "InfraInterface" })
    );
  });

  test("saving a new match sends the user's choices and leaves the default modification type to the backend", async () => {
    // GIVEN
    const onSuccess = vi.fn();
    const component = await render(
      <NodeRelationshipMatchForm schema={relationshipMatchSchema} onSuccess={onSuccess} />
    );
    await component.getByLabelText("Trigger").click();
    await component.getByRole("option", { name: "Device changes" }).click();
    await component.getByLabelText("Relationship Name").click();
    await component.getByRole("option", { name: "Interfaces" }).click();
    await component.getByLabelText("Peer").click();
    await component.getByRole("option", { name: "eth0" }).click();

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect.poll(() => onSuccess).toHaveBeenCalledWith(savedMatch);
    expect(createObject).toHaveBeenCalledWith(
      expect.objectContaining({
        objectKind: "CoreNodeTriggerRelationshipMatch",
        data: {
          trigger: { id: "rule-device-changes" },
          relationship_name: { value: "interfaces" },
          peer: { value: "interface-eth0" },
        },
      })
    );
    await expect.element(component.getByText("Node relationship match created!")).toBeVisible();
  });

  test("saving an existing match sends the attributes that changed", async () => {
    // GIVEN
    const onSuccess = vi.fn();
    const component = await render(
      <NodeRelationshipMatchForm
        schema={relationshipMatchSchema}
        currentObject={storedMatch}
        isUpdate
        onSuccess={onSuccess}
      />
    );
    await component.getByLabelText("Modification Type").click();
    await component.getByRole("option", { name: "Removed" }).click();

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect.poll(() => onSuccess).toHaveBeenCalledWith(savedMatch);
    // The peer and the trigger are not checked: the form sends them again even when they did not change.
    expect(updateObject).toHaveBeenCalledWith(
      expect.objectContaining({
        objectKind: "CoreNodeTriggerRelationshipMatch",
        data: expect.objectContaining({
          id: "match-id",
          modification_type: { value: "removed" },
        }),
      })
    );
    expect(updateObject).not.toHaveBeenCalledWith(
      expect.objectContaining({
        data: expect.objectContaining({ relationship_name: expect.anything() }),
      })
    );
    await expect.element(component.getByText("Node relationship match updated!")).toBeVisible();
  });

  test("a match needs a trigger and a relationship name", async () => {
    // GIVEN
    const component = await render(<NodeRelationshipMatchForm schema={relationshipMatchSchema} />);

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect.poll(() => component.getByText("Required").elements().length).toBe(2);
    expect(createObject).not.toHaveBeenCalled();
  });

  test("cancelling closes the form without saving", async () => {
    // GIVEN
    const onCancel = vi.fn();
    const component = await render(
      <NodeRelationshipMatchForm schema={relationshipMatchSchema} onCancel={onCancel} />
    );

    // WHEN
    await component.getByRole("button", { name: "Cancel" }).click();

    // THEN
    expect(onCancel).toHaveBeenCalledOnce();
    expect(createObject).not.toHaveBeenCalled();
  });
});
