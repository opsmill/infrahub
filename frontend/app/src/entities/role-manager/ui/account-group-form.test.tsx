import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { cleanup } from "vitest-browser-react";

import { store } from "@/shared/stores";

import type { NodeFieldsWithMetadata } from "@/entities/nodes/object/domain/model/node";
import { createObject } from "@/entities/nodes/object/domain/use-cases/create-object";
import { updateObject } from "@/entities/nodes/object/domain/use-cases/update-object";
import { getRelationships } from "@/entities/nodes/relationships/domain/use-cases/get-relationships";
import { genericSchemasAtom, nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { render } from "../../../../tests/components/render";
import {
  generateFieldMetadata,
  generateNodeAttributeWithMetadata,
  generateRelationshipNode,
  generateRelationshipNodeWithMetadata,
} from "../../../../tests/fake/node";
import {
  generateAttributeSchema,
  generateNodeSchema,
  generateRelationshipSchema,
} from "../../../../tests/fake/schema";
import { AccountGroupForm } from "./account-group-form";

vi.mock("@/entities/nodes/object/domain/use-cases/create-object");
vi.mock("@/entities/nodes/object/domain/use-cases/update-object");
vi.mock("@/entities/nodes/relationships/domain/use-cases/get-relationships");

const accountGroupSchema = generateNodeSchema({
  kind: "CoreAccountGroup",
  name: "AccountGroup",
  namespace: "Core",
  label: "Account group",
  attributes: [
    generateAttributeSchema({ name: "name", label: "Name", kind: "Text" }),
    generateAttributeSchema({ name: "description", label: "Description", kind: "Text" }),
    generateAttributeSchema({ name: "label", label: "Label", kind: "Text" }),
    generateAttributeSchema({
      name: "group_type",
      label: "Type",
      kind: "Text",
      enum: ["default", "internal"],
      default_value: "default",
    }),
  ],
  relationships: [
    generateRelationshipSchema({
      name: "roles",
      label: "Roles",
      peer: "CoreAccountRole",
      cardinality: "many",
    }),
    generateRelationshipSchema({
      name: "members",
      label: "Members",
      peer: "CoreAccount",
      cardinality: "many",
    }),
  ],
});

const administratorRole = generateRelationshipNode({
  id: "role-administrator",
  display_label: "Administrator",
  __typename: "CoreAccountRole",
});

const aliceAccount = generateRelationshipNode({
  id: "account-alice",
  display_label: "Alice",
  __typename: "CoreAccount",
});

const savedGroup = {
  id: "group-id",
  display_label: "Engineers",
  __typename: "CoreAccountGroup",
};

describe("AccountGroupForm", () => {
  beforeEach(() => {
    store.set(nodeSchemasAtom, [accountGroupSchema]);
    store.set(genericSchemasAtom, []);
    vi.mocked(createObject).mockResolvedValue(savedGroup);
    vi.mocked(updateObject).mockResolvedValue(savedGroup);
    vi.mocked(getRelationships).mockImplementation(async ({ peer }) =>
      peer === "CoreAccountRole" ? [administratorRole] : [aliceAccount]
    );
  });

  afterEach(async () => {
    // The form throws when its schema is missing, so it must be unmounted before the schemas are cleared.
    await cleanup();
    store.set(nodeSchemasAtom, []);
    vi.resetAllMocks();
  });

  test("a new group opens on the schema's default type", async () => {
    // GIVEN
    const currentObject = undefined;

    // WHEN
    const component = await render(<AccountGroupForm currentObject={currentObject} />);

    // THEN
    await expect.element(component.getByLabelText("Type")).toHaveTextContent("default");
    await expect.element(component.getByLabelText("Name")).toHaveValue("");
    await expect.element(component.getByLabelText("Description")).toHaveValue("");
    await expect.element(component.getByLabelText("Label")).toHaveValue("");
  });

  test("an existing group opens with its stored values", async () => {
    // GIVEN
    const currentObject: NodeFieldsWithMetadata = {
      id: "group-id",
      __typename: "CoreAccountGroup",
      display_label: "Engineers",
      name: generateNodeAttributeWithMetadata({ value: "Engineers" }),
      description: generateNodeAttributeWithMetadata({ value: "Builds the platform" }),
      label: generateNodeAttributeWithMetadata({ value: "Engineering" }),
      group_type: generateNodeAttributeWithMetadata({ value: "default", is_default: true }),
      roles: {
        edges: [generateRelationshipNodeWithMetadata({ node: administratorRole })],
        ...generateFieldMetadata(),
      },
      members: {
        edges: [generateRelationshipNodeWithMetadata({ node: aliceAccount })],
        ...generateFieldMetadata(),
      },
    };

    // WHEN
    const component = await render(<AccountGroupForm currentObject={currentObject} />);

    // THEN
    await expect.element(component.getByLabelText("Name")).toHaveValue("Engineers");
    await expect
      .element(component.getByLabelText("Description"))
      .toHaveValue("Builds the platform");
    await expect.element(component.getByLabelText("Label")).toHaveValue("Engineering");
    await expect.element(component.getByLabelText("Type")).toHaveTextContent("default");
    await expect.element(component.getByText("Administrator")).toBeVisible();
    await expect.element(component.getByText("Alice")).toBeVisible();
  });

  test("saving a new group sends the user's choices and leaves the default type to the backend", async () => {
    // GIVEN
    const onSuccess = vi.fn();
    const component = await render(<AccountGroupForm onSuccess={onSuccess} />);
    await component.getByLabelText("Name").fill("Engineers");
    await component.getByLabelText("Description").fill("Builds the platform");
    await component.getByLabelText("Roles").click();
    await component.getByRole("option", { name: "Administrator" }).click();
    await component.getByLabelText("Roles").click();
    await component.getByLabelText("Members").click();
    await component.getByRole("option", { name: "Alice" }).click();
    await component.getByLabelText("Members").click();

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect.poll(() => onSuccess).toHaveBeenCalledWith(savedGroup);
    expect(createObject).toHaveBeenCalledWith(
      expect.objectContaining({
        objectKind: "CoreAccountGroup",
        data: {
          name: { value: "Engineers" },
          description: { value: "Builds the platform" },
          roles: { peers: [{ id: "role-administrator" }] },
          members: { peers: [{ id: "account-alice" }] },
        },
      })
    );
    await expect.element(component.getByText("Group created!")).toBeVisible();
  });

  test("saving an existing group sends only what changed", async () => {
    // GIVEN
    const onSuccess = vi.fn();
    const currentObject: NodeFieldsWithMetadata = {
      id: "group-id",
      __typename: "CoreAccountGroup",
      display_label: "Engineers",
      name: generateNodeAttributeWithMetadata({ value: "Engineers" }),
      description: generateNodeAttributeWithMetadata({ value: "Builds the platform" }),
      label: generateNodeAttributeWithMetadata({ value: "Engineering" }),
      group_type: generateNodeAttributeWithMetadata({ value: "default", is_default: true }),
      roles: {
        edges: [generateRelationshipNodeWithMetadata({ node: administratorRole })],
        ...generateFieldMetadata(),
      },
      members: { edges: [], ...generateFieldMetadata() },
    };
    const component = await render(
      <AccountGroupForm currentObject={currentObject} onSuccess={onSuccess} />
    );
    await component.getByLabelText("Type").click();
    await component.getByRole("option", { name: "internal", exact: true }).click();
    await component.getByLabelText("Description").fill("");
    await component.getByRole("button", { name: "Remove" }).click();

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect.poll(() => onSuccess).toHaveBeenCalledWith(savedGroup);
    expect(updateObject).toHaveBeenCalledWith(
      expect.objectContaining({
        objectKind: "CoreAccountGroup",
        data: {
          id: "group-id",
          group_type: { value: "internal" },
          description: { value: null },
          roles: { peers: [] },
        },
      })
    );
    await expect.element(component.getByText("Group updated!")).toBeVisible();
  });

  test("a group needs a name", async () => {
    // GIVEN
    const component = await render(<AccountGroupForm />);

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect.element(component.getByText("Required")).toBeVisible();
    expect(createObject).not.toHaveBeenCalled();
  });

  test("cancelling closes the form without saving", async () => {
    // GIVEN
    const onCancel = vi.fn();
    const component = await render(<AccountGroupForm onCancel={onCancel} />);

    // WHEN
    await component.getByRole("button", { name: "Cancel" }).click();

    // THEN
    expect(onCancel).toHaveBeenCalledOnce();
    expect(createObject).not.toHaveBeenCalled();
  });
});
