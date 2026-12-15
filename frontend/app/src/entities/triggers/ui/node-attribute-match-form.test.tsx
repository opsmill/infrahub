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
import { NodeAttributeMatchForm } from "./node-attribute-match-form";

vi.mock("@/entities/nodes/object/domain/use-cases/create-object");
vi.mock("@/entities/nodes/object/domain/use-cases/get-object");
vi.mock("@/entities/nodes/object/domain/use-cases/update-object");
vi.mock("@/entities/nodes/relationships/domain/use-cases/get-relationships");

const attributeMatchSchema = generateNodeSchema({
  kind: "CoreNodeTriggerAttributeMatch",
  name: "NodeTriggerAttributeMatch",
  namespace: "Core",
  label: "Node Trigger Attribute Match",
  attributes: [
    generateAttributeSchema({
      name: "attribute_name",
      label: "Attribute Name",
      kind: "Text",
      optional: false,
    }),
    generateAttributeSchema({ name: "value", label: "Value", kind: "Text", optional: true }),
    generateAttributeSchema({
      name: "value_previous",
      label: "Value Previous",
      kind: "Text",
      optional: true,
    }),
    generateAttributeSchema({
      name: "value_match",
      label: "Value Match",
      kind: "Dropdown",
      optional: false,
      default_value: "value",
      choices: [
        { name: "value", label: "Value" },
        { name: "value_previous", label: "Value Previous" },
        { name: "value_full", label: "Full value match" },
        { name: "any", label: "Any" },
      ],
    }),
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
  attributes: [
    generateAttributeSchema({ name: "description", label: "Description", kind: "Text" }),
    generateAttributeSchema({ name: "serial_number", label: "Serial number", kind: "Text" }),
  ],
});

const deviceChangesRule = generateRelationshipNode({
  id: "rule-device-changes",
  display_label: "Device changes",
  __typename: "CoreNodeTriggerRule",
});

const savedMatch = {
  id: "match-id",
  display_label: "description",
  __typename: "CoreNodeTriggerAttributeMatch",
};

describe("NodeAttributeMatchForm", () => {
  beforeEach(() => {
    store.set(nodeSchemasAtom, [attributeMatchSchema, triggerRuleSchema, deviceSchema]);
    store.set(genericSchemasAtom, []);
    vi.mocked(createObject).mockResolvedValue(savedMatch);
    vi.mocked(updateObject).mockResolvedValue(savedMatch);
    vi.mocked(getRelationships).mockResolvedValue([deviceChangesRule]);
    vi.mocked(getObject).mockImplementation(async ({ objectId }) => {
      if (objectId !== deviceChangesRule.id) throw new Error(`Cannot find rule ${objectId}`);

      return {
        ...deviceChangesRule,
        node_kind: generateNodeAttributeWithMetadata({ value: "InfraDevice" }),
      };
    });
  });

  afterEach(async () => {
    // The form throws when its schema is missing, so it must be unmounted before the schemas are cleared.
    await cleanup();
    store.set(nodeSchemasAtom, []);
    vi.resetAllMocks();
  });

  test("a new match opens on the schema's default value match", async () => {
    // GIVEN
    const currentObject = undefined;

    // WHEN
    const component = await render(
      <NodeAttributeMatchForm schema={attributeMatchSchema} currentObject={currentObject} />
    );

    // THEN
    await expect
      .poll(() => component.getByLabelText("Value Match").element().textContent?.trim())
      .toBe("Value");
    await expect.element(component.getByLabelText("Value", { exact: true })).toHaveValue("");
    await expect
      .element(component.getByLabelText("Value Previous", { exact: true }))
      .toHaveValue("");
  });

  test("an existing match opens with its stored values", async () => {
    // GIVEN
    const currentObject: NodeFieldsWithMetadata = {
      id: "match-id",
      __typename: "CoreNodeTriggerAttributeMatch",
      display_label: "description",
      attribute_name: generateNodeAttributeWithMetadata({ value: "description" }),
      value: generateNodeAttributeWithMetadata({ value: "core switch" }),
      value_previous: generateNodeAttributeWithMetadata({ value: "access switch" }),
      value_match: generateNodeAttributeWithMetadata({ value: "value", is_default: true }),
      trigger: generateRelationshipNodeWithMetadata({ node: deviceChangesRule }),
    };

    // WHEN
    const component = await render(
      <NodeAttributeMatchForm
        schema={attributeMatchSchema}
        currentObject={currentObject}
        isUpdate
      />
    );

    // THEN
    await expect
      .element(component.getByLabelText("Attribute Name"))
      .toHaveTextContent("Description");
    await expect
      .element(component.getByLabelText("Value", { exact: true }))
      .toHaveValue("core switch");
    await expect
      .element(component.getByLabelText("Value Previous", { exact: true }))
      .toHaveValue("access switch");
    await expect
      .poll(() => component.getByLabelText("Value Match").element().textContent?.trim())
      .toBe("Value");
    await expect.element(component.getByLabelText("Trigger")).toHaveTextContent("Device changes");
  });

  test("the attribute name lists the attributes of the trigger's node kind", async () => {
    // GIVEN
    const component = await render(<NodeAttributeMatchForm schema={attributeMatchSchema} />);
    await component.getByLabelText("Trigger").click();
    await component.getByRole("option", { name: "Device changes" }).click();

    // WHEN
    await component.getByLabelText("Attribute Name").click();

    // THEN
    await expect.element(component.getByRole("option", { name: "Description" })).toBeVisible();
    await expect.element(component.getByRole("option", { name: "Serial number" })).toBeVisible();
  });

  test("saving a new match sends the user's choices and leaves the default value match to the backend", async () => {
    // GIVEN
    const onSuccess = vi.fn();
    const component = await render(
      <NodeAttributeMatchForm schema={attributeMatchSchema} onSuccess={onSuccess} />
    );
    await component.getByLabelText("Trigger").click();
    await component.getByRole("option", { name: "Device changes" }).click();
    await component.getByLabelText("Attribute Name").click();
    await component.getByRole("option", { name: "Description" }).click();
    await component.getByLabelText("Value", { exact: true }).fill("core switch");

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect.poll(() => onSuccess).toHaveBeenCalledWith(savedMatch);
    expect(createObject).toHaveBeenCalledWith(
      expect.objectContaining({
        objectKind: "CoreNodeTriggerAttributeMatch",
        data: {
          trigger: { id: "rule-device-changes" },
          attribute_name: { value: "description" },
          value: { value: "core switch" },
        },
      })
    );
    await expect.element(component.getByText("Node attribute match created!")).toBeVisible();
  });

  test("saving an existing match sends the attributes that changed", async () => {
    // GIVEN
    const onSuccess = vi.fn();
    const currentObject: NodeFieldsWithMetadata = {
      id: "match-id",
      __typename: "CoreNodeTriggerAttributeMatch",
      display_label: "description",
      attribute_name: generateNodeAttributeWithMetadata({ value: "description" }),
      value: generateNodeAttributeWithMetadata({ value: "core switch" }),
      value_previous: generateNodeAttributeWithMetadata({ value: "access switch" }),
      value_match: generateNodeAttributeWithMetadata({ value: "value", is_default: true }),
      trigger: generateRelationshipNodeWithMetadata({ node: deviceChangesRule }),
    };
    const component = await render(
      <NodeAttributeMatchForm
        schema={attributeMatchSchema}
        currentObject={currentObject}
        isUpdate
        onSuccess={onSuccess}
      />
    );
    await component.getByLabelText("Value Match").click();
    await component.getByRole("option", { name: "Value Previous", exact: true }).click();
    await component.getByLabelText("Value", { exact: true }).fill("");

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect.poll(() => onSuccess).toHaveBeenCalledWith(savedMatch);
    // The trigger is not checked: the form sends it again even when it did not change.
    expect(updateObject).toHaveBeenCalledWith(
      expect.objectContaining({
        objectKind: "CoreNodeTriggerAttributeMatch",
        data: expect.objectContaining({
          id: "match-id",
          value_match: { value: "value_previous" },
          value: { value: null },
        }),
      })
    );
    expect(updateObject).not.toHaveBeenCalledWith(
      expect.objectContaining({
        data: expect.objectContaining({ attribute_name: expect.anything() }),
      })
    );
    expect(updateObject).not.toHaveBeenCalledWith(
      expect.objectContaining({
        data: expect.objectContaining({ value_previous: expect.anything() }),
      })
    );
    await expect.element(component.getByText("Node attribute match updated!")).toBeVisible();
  });

  test("a match needs a trigger and an attribute name", async () => {
    // GIVEN
    const component = await render(<NodeAttributeMatchForm schema={attributeMatchSchema} />);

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
      <NodeAttributeMatchForm schema={attributeMatchSchema} onCancel={onCancel} />
    );

    // WHEN
    await component.getByRole("button", { name: "Cancel" }).click();

    // THEN
    expect(onCancel).toHaveBeenCalledOnce();
    expect(createObject).not.toHaveBeenCalled();
  });
});
