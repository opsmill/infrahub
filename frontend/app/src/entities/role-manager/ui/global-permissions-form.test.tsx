import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { cleanup } from "vitest-browser-react";

import { store } from "@/shared/stores";

import { createObject } from "@/entities/nodes/object/domain/use-cases/create-object";
import { updateObject } from "@/entities/nodes/object/domain/use-cases/update-object";
import { getRelationships } from "@/entities/nodes/relationships/domain/use-cases/get-relationships";
import { genericSchemasAtom, nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { render } from "../../../../tests/components/render";
import {
  generateGlobalPermissionObject,
  generateGlobalPermissionSchema,
} from "../../../../tests/fake/global-permission";
import {
  generateNodeAttributeWithMetadata,
  generateRelationshipNode,
} from "../../../../tests/fake/node";
import { GlobalPermissionForm } from "./global-permissions-form";

vi.mock("@/entities/nodes/object/domain/use-cases/create-object");
vi.mock("@/entities/nodes/object/domain/use-cases/update-object");
vi.mock("@/entities/nodes/relationships/domain/use-cases/get-relationships");

const savedPermission = {
  id: "global-permission-id",
  display_label: "global:merge_branch:allow_all",
  __typename: "CoreGlobalPermission",
};

describe("GlobalPermissionForm", () => {
  beforeEach(() => {
    store.set(nodeSchemasAtom, [generateGlobalPermissionSchema()]);
    store.set(genericSchemasAtom, []);
    vi.mocked(createObject).mockResolvedValue(savedPermission);
    vi.mocked(updateObject).mockResolvedValue(savedPermission);
    vi.mocked(getRelationships).mockResolvedValue([
      generateRelationshipNode({
        id: "role-administrator",
        display_label: "Administrator",
        __typename: "CoreAccountRole",
      }),
    ]);
  });

  afterEach(async () => {
    // The form throws when its schema is missing, so it must be unmounted before the schemas are cleared.
    await cleanup();
    store.set(nodeSchemasAtom, []);
    vi.resetAllMocks();
  });

  test("a new permission opens on the schema's default decision, with each decision explained", async () => {
    // GIVEN
    const currentObject = undefined;

    // WHEN
    const component = await render(<GlobalPermissionForm currentObject={currentObject} />);

    // THEN
    await expect.element(component.getByRole("radio", { name: /^Allow/ })).toBeChecked();
    await expect.element(component.getByText("Even if another permission allows it")).toBeVisible();
    await expect.element(component.getByText("Unless another permission denies it")).toBeVisible();
    await expect
      .poll(() => component.getByLabelText("Action").element().textContent?.trim())
      .toBe("");
    await expect.element(component.getByRole("button", { name: "Remove" })).not.toBeInTheDocument();
  });

  test("an existing permission opens with its stored values", async () => {
    // GIVEN
    const currentObject = generateGlobalPermissionObject();

    // WHEN
    const component = await render(<GlobalPermissionForm currentObject={currentObject} />);

    // THEN
    await expect.element(component.getByLabelText("Action")).toHaveTextContent("Merge Branch");
    await expect.element(component.getByRole("radio", { name: /^Deny/ })).toBeChecked();
    await expect.element(component.getByText("Administrator")).toBeVisible();
  });

  test("saving a new permission sends the user's choices and confirms the save", async () => {
    // GIVEN
    const onSuccess = vi.fn();
    const component = await render(<GlobalPermissionForm onSuccess={onSuccess} />);
    await component.getByLabelText("Action").click();
    await component.getByRole("option", { name: "Merge Branch" }).click();
    await component.getByText(/^Deny/).click();
    await component.getByLabelText("Roles").click();
    await component.getByRole("option", { name: "Administrator" }).click();
    await component.getByLabelText("Roles").click();

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect.poll(() => onSuccess).toHaveBeenCalledWith(savedPermission);
    expect(createObject).toHaveBeenCalledWith(
      expect.objectContaining({
        objectKind: "CoreGlobalPermission",
        data: {
          action: { value: "merge_branch" },
          decision: { value: 1 },
          roles: [{ id: "role-administrator" }],
        },
      })
    );
    await expect.element(component.getByText("Global permission created!")).toBeVisible();
  });

  test("a new permission that keeps the default decision leaves it to the backend", async () => {
    // GIVEN
    const component = await render(<GlobalPermissionForm />);
    await component.getByLabelText("Action").click();
    await component.getByRole("option", { name: "Merge Branch" }).click();

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect
      .poll(() => createObject)
      .toHaveBeenCalledWith(
        expect.objectContaining({
          objectKind: "CoreGlobalPermission",
          data: { action: { value: "merge_branch" } },
        })
      );
  });

  test("saving an existing permission sends only what changed", async () => {
    // GIVEN
    const onSuccess = vi.fn();
    const component = await render(
      <GlobalPermissionForm
        currentObject={generateGlobalPermissionObject()}
        onSuccess={onSuccess}
      />
    );
    await component.getByText(/^Allow/).click();

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect.poll(() => onSuccess).toHaveBeenCalledWith(savedPermission);
    // The unchanged roles are left unchecked because the form sends them again on every update.
    expect(updateObject).toHaveBeenCalledWith(
      expect.objectContaining({
        objectKind: "CoreGlobalPermission",
        data: expect.objectContaining({ id: "global-permission-id", decision: { value: 6 } }),
      })
    );
    expect(updateObject).not.toHaveBeenCalledWith(
      expect.objectContaining({
        data: expect.objectContaining({ action: expect.anything() }),
      })
    );
    await expect.element(component.getByText("Global permission updated!")).toBeVisible();
  });

  test("removing every role clears the roles", async () => {
    // GIVEN
    const onSuccess = vi.fn();
    const component = await render(
      <GlobalPermissionForm
        currentObject={generateGlobalPermissionObject()}
        onSuccess={onSuccess}
      />
    );
    await component.getByRole("button", { name: "Remove" }).click();

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect.poll(() => onSuccess).toHaveBeenCalledWith(savedPermission);
    expect(updateObject).toHaveBeenCalledWith(
      expect.objectContaining({
        objectKind: "CoreGlobalPermission",
        data: { id: "global-permission-id", roles: null },
      })
    );
  });

  test("a stored action that the schema does not offer still shows", async () => {
    // GIVEN
    const currentObject = generateGlobalPermissionObject({
      action: {
        ...generateNodeAttributeWithMetadata({ value: "manage_ownership" }),
        label: "Manage Ownership",
      },
    });

    // WHEN
    const component = await render(<GlobalPermissionForm currentObject={currentObject} />);

    // THEN
    await expect.element(component.getByLabelText("Action")).toHaveTextContent("Manage Ownership");
  });

  test("a permission needs an action", async () => {
    // GIVEN
    const component = await render(<GlobalPermissionForm />);

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect.element(component.getByText("Required")).toBeVisible();
    expect(createObject).not.toHaveBeenCalled();
  });

  test("a failed save reports no success", async () => {
    // GIVEN
    const consoleError = vi.spyOn(console, "error").mockImplementation(() => {});
    vi.mocked(updateObject).mockRejectedValue(new Error("Permission denied"));
    const onSuccess = vi.fn();
    const component = await render(
      <GlobalPermissionForm
        currentObject={generateGlobalPermissionObject()}
        onSuccess={onSuccess}
      />
    );
    await component.getByText(/^Allow/).click();

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect
      .poll(() => consoleError)
      .toHaveBeenCalledWith("An error occurred while updating the object: ", expect.any(Error));
    expect(onSuccess).not.toHaveBeenCalled();
    await expect.element(component.getByText("Global permission updated!")).not.toBeInTheDocument();
  });

  test("cancelling closes the form without saving", async () => {
    // GIVEN
    const onCancel = vi.fn();
    const component = await render(<GlobalPermissionForm onCancel={onCancel} />);

    // WHEN
    await component.getByRole("button", { name: "Cancel" }).click();

    // THEN
    expect(onCancel).toHaveBeenCalledOnce();
    expect(createObject).not.toHaveBeenCalled();
  });
});
