import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { store } from "@/shared/stores";

import { createObject } from "@/entities/nodes/object/domain/use-cases/create-object";
import { updateObject } from "@/entities/nodes/object/domain/use-cases/update-object";
import { getRelationships } from "@/entities/nodes/relationships/domain/use-cases/get-relationships";
import {
  genericSchemasAtom,
  namespacesAtom,
  nodeSchemasAtom,
} from "@/entities/schema/stores/schema.atom";

import { render } from "../../../../tests/components/render";
import {
  ALLOW_ALL_DECISION,
  generateAccountRole,
  generateDeviceSchema,
  generateObjectPermissionSchema,
  generateStoredAttribute,
  generateStoredObjectPermission,
  INFRA_NAMESPACE,
} from "../../../../tests/fake/object-permission";
import { ObjectPermissionForm } from "./object-permissions-form";

vi.mock("@/entities/nodes/object/domain/use-cases/create-object");
vi.mock("@/entities/nodes/object/domain/use-cases/update-object");
vi.mock("@/entities/nodes/relationships/domain/use-cases/get-relationships");

const DECISION_DESCRIPTIONS = [
  "Unless a narrower permission allows it",
  "Other branches need another permission",
  "Every branch except the default branch",
  "The default branch and every other branch",
];

const savedPermission = {
  id: "permission-id",
  display_label: "object:Infra:Device:delete:deny",
  __typename: "CoreObjectPermission",
};

describe("ObjectPermissionForm", () => {
  beforeEach(() => {
    store.set(nodeSchemasAtom, [generateObjectPermissionSchema(), generateDeviceSchema()]);
    store.set(genericSchemasAtom, []);
    store.set(namespacesAtom, [INFRA_NAMESPACE]);
    vi.mocked(createObject).mockResolvedValue(savedPermission);
    vi.mocked(updateObject).mockResolvedValue(savedPermission);
    vi.mocked(getRelationships).mockResolvedValue([generateAccountRole()]);
  });

  afterEach(() => {
    store.set(nodeSchemasAtom, []);
    store.set(namespacesAtom, []);
    vi.resetAllMocks();
  });

  test("a new permission opens on the default decision, with each decision explained", async () => {
    // GIVEN
    const currentObject = undefined;

    // WHEN
    const component = await render(<ObjectPermissionForm currentObject={currentObject} />);

    // THEN
    await expect
      .element(component.getByRole("radio", { name: "Allow in all branches" }))
      .toBeChecked();
    for (const description of DECISION_DESCRIPTIONS) {
      await expect.element(component.getByText(description)).toBeVisible();
    }
  });

  test("an existing permission opens with its stored values", async () => {
    // GIVEN
    const currentObject = generateStoredObjectPermission({
      decision: generateStoredAttribute(ALLOW_ALL_DECISION, { is_default: true }),
    });

    // WHEN
    const component = await render(<ObjectPermissionForm currentObject={currentObject} />);

    // THEN
    await expect.element(component.getByLabelText("Namespace")).toHaveTextContent("Infra");
    // The kind's namespace shows as a badge right after its label.
    await expect
      .element(component.getByLabelText("Name", { exact: true }))
      .toHaveTextContent("DeviceInfra");
    await expect.element(component.getByLabelText("Action")).toHaveTextContent("Update");
    await expect
      .element(component.getByRole("radio", { name: "Allow in all branches" }))
      .toBeChecked();
    await expect.element(component.getByText("Administrator")).toBeVisible();
  });

  test("saving a new permission sends the user's choices and confirms the save", async () => {
    // GIVEN
    const onSuccess = vi.fn();
    const component = await render(<ObjectPermissionForm onSuccess={onSuccess} />);
    await component.getByLabelText("Namespace").click();
    await component.getByRole("option", { name: "Infra", exact: true }).click();
    await component.getByLabelText("Name", { exact: true }).click();
    await component.getByRole("option", { name: /^Device/ }).click();
    await component.getByLabelText("Action").click();
    await component.getByRole("option", { name: "Delete", exact: true }).click();
    await component.getByText("Deny everywhere").click();
    await component.getByLabelText("Roles").click();
    await component.getByRole("option", { name: "Administrator" }).click();
    await component.getByLabelText("Roles").click();

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect.poll(() => onSuccess).toHaveBeenCalledWith(savedPermission);
    expect(createObject).toHaveBeenCalledWith(
      expect.objectContaining({
        objectKind: "CoreObjectPermission",
        data: {
          namespace: { value: "Infra" },
          name: { value: "Device" },
          action: { value: "delete" },
          decision: { value: 1 },
          roles: [{ id: "role-administrator" }],
        },
      })
    );
    await expect.element(component.getByText("Object permission created!")).toBeVisible();
  });

  test("a new permission that keeps the default decision leaves it to the backend", async () => {
    // GIVEN
    const component = await render(<ObjectPermissionForm />);
    await component.getByLabelText("Namespace").click();
    await component.getByRole("option", { name: "*", exact: true }).click();
    await component.getByLabelText("Name", { exact: true }).click();
    await component.getByRole("option", { name: "*", exact: true }).click();
    await component.getByLabelText("Action").click();
    await component.getByRole("option", { name: "View", exact: true }).click();

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect
      .poll(() => createObject)
      .toHaveBeenCalledWith(
        expect.objectContaining({
          objectKind: "CoreObjectPermission",
          data: { namespace: { value: "*" }, name: { value: "*" }, action: { value: "view" } },
        })
      );
  });

  test("a permission needs a namespace, a kind and an action", async () => {
    // GIVEN
    const component = await render(<ObjectPermissionForm />);

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect.poll(() => component.getByText("Required").elements().length).toBe(3);
    expect(createObject).not.toHaveBeenCalled();
  });

  test("saving an existing permission sends only what changed", async () => {
    // GIVEN
    const onSuccess = vi.fn();
    const component = await render(
      <ObjectPermissionForm
        currentObject={generateStoredObjectPermission()}
        onSuccess={onSuccess}
      />
    );
    await component.getByText("Allow on other branches").click();
    await component.getByRole("button", { name: "Remove" }).click();

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect.poll(() => onSuccess).toHaveBeenCalledWith(savedPermission);
    expect(updateObject).toHaveBeenCalledWith(
      expect.objectContaining({
        objectKind: "CoreObjectPermission",
        data: { id: "permission-id", decision: { value: 4 }, roles: null },
      })
    );
    await expect.element(component.getByText("Object permission updated!")).toBeVisible();
  });

  test("saving an existing permission without changes sends nothing", async () => {
    // GIVEN
    const component = await render(
      <ObjectPermissionForm currentObject={generateStoredObjectPermission()} />
    );

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    // Nothing on screen changes, so the submit handler gets time to run before the check.
    await new Promise((resolve) => setTimeout(resolve, 200));
    expect(updateObject).not.toHaveBeenCalled();
  });
});
