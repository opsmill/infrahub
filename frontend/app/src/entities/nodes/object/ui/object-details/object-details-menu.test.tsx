import { afterAll, beforeAll, describe, expect, it, vi } from "vitest";

import { store } from "@/shared/stores";

import type { NodeObject } from "@/entities/nodes/object/domain/model/node";
import { deleteObject } from "@/entities/nodes/object/domain/use-cases/delete-object";
import type { NodePermissionData, Permission } from "@/entities/permission/domain/model/permission";
import { getPermission } from "@/entities/permission/domain/rules/get-permission";
import { nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { renderOnWorkingBranch as render } from "../../../../../../tests/components/render";
import { initPointerTracking } from "../../../../../../tests/components/utils";
import { generateBranch } from "../../../../../../tests/fake/branch";
import {
  generateNodePermissionData,
  generatePermission,
} from "../../../../../../tests/fake/permission";
import { generateNodeSchema } from "../../../../../../tests/fake/schema";
import { deferred } from "../../../../../../tests/helpers/deferred";
import { DetailsButtons } from "./action-buttons/details-buttons";
import { ObjectDetailsMenu } from "./object-details-menu";

vi.mock("@/entities/nodes/object/domain/use-cases/delete-object");

const deviceSchema = generateNodeSchema({
  kind: "TestDevice",
  namespace: "Test",
  name: "Device",
  label: "Device",
});

const device = {
  id: "device-1",
  __typename: "TestDevice",
  display_label: "atl1-edge",
} as NodeObject;

const UPDATE_DENIED = "You don't have permission to update this object.";
const DELETE_DENIED = "You don't have permission to delete this object.";

const permissionForNode = (node: Partial<NodePermissionData>): Permission =>
  getPermission(undefined, { node: generateNodePermissionData(node) });

const initialNodeSchemas = store.get(nodeSchemasAtom);

beforeAll(() => {
  store.set(nodeSchemasAtom, [deviceSchema]);
});

afterAll(() => {
  store.set(nodeSchemasAtom, initialNodeSchemas);
});

async function openMenu(permission: Permission, objectData = device) {
  const component = await render(
    <ObjectDetailsMenu
      objectSchema={deviceSchema}
      objectData={objectData}
      permission={permission}
    />,
    generateBranch({ name: "work" })
  );
  await initPointerTracking(component.locator);
  await component.getByTestId("object-details-menu").click();
  return component;
}

describe("ObjectDetailsMenu", () => {
  it.each([
    { object: device, expected: "/objects/TestDevice?branch=work" },
    {
      object: { ...device, parent: { node: { __typename: "TestRack", id: "rack-1" } } },
      expected: "/objects/TestRack/rack-1?branch=work",
    },
  ])(
    "returns to $expected after deletion if the user stayed on the page",
    async ({ object, expected }) => {
      const initialUrl = window.location.href;
      try {
        window.history.replaceState(null, "", "/objects/TestDevice/device-1?branch=work");
        vi.mocked(deleteObject).mockResolvedValue(undefined);
        const page = await openMenu(generatePermission(), object);
        await page.getByRole("menuitem", { name: "Delete" }).click();
        await page.getByTestId("modal-delete-confirm").click();

        await expect.poll(() => window.location.pathname + window.location.search).toBe(expected);
      } finally {
        vi.mocked(deleteObject).mockReset();
        window.history.replaceState(null, "", initialUrl);
      }
    }
  );

  it("keeps the previous tab and branch when Back is pressed during deletion", async () => {
    const initialUrl = window.location.href;
    const request = deferred<void>();
    vi.mocked(deleteObject).mockReturnValue(request.promise);
    const previous = "/objects/TestDevice/device-1/tasks";
    try {
      window.history.replaceState(null, "", previous);
      window.history.pushState(null, "", "/objects/TestDevice/device-1?branch=work");
      const page = await openMenu(generatePermission());
      await page.getByRole("menuitem", { name: "Delete" }).click();
      await page.getByTestId("modal-delete-confirm").click();
      await expect.poll(() => vi.mocked(deleteObject).mock.calls.length).toBe(1);

      window.history.back();
      await expect.poll(() => window.location.pathname).toBe(previous);
      request.resolve();

      await expect.element(page.getByText(/Object .* deleted/)).toBeVisible();
      expect(window.location.pathname + window.location.search).toBe(previous);
    } finally {
      vi.mocked(deleteObject).mockReset();
      window.history.replaceState(null, "", initialUrl);
    }
  });

  it("offers every change of a node that allows it", async () => {
    // WHEN
    const component = await openMenu(permissionForNode({}));

    // THEN
    for (const name of ["Edit", "Groups", "Convert object type", "Delete"]) {
      await expect
        .element(component.getByRole("menuitem", { name }))
        .not.toHaveAttribute("aria-disabled");
    }
  });

  it("explains on Edit that the user cannot update this node", async () => {
    // GIVEN
    const component = await openMenu(permissionForNode({ update: "DENY" }));

    // WHEN
    await component.getByRole("menuitem", { name: "Edit" }).hover();

    // THEN
    await expect
      .element(component.getByRole("menuitem", { name: "Edit" }))
      .toHaveAttribute("aria-disabled", "true");
    await expect.element(component.getByRole("tooltip", { name: UPDATE_DENIED })).toBeVisible();
  });

  it("explains on Delete that the user cannot delete this node", async () => {
    // GIVEN
    const component = await openMenu(permissionForNode({ delete: "DENY" }));

    // WHEN
    await component.getByRole("menuitem", { name: "Delete" }).hover();

    // THEN
    await expect
      .element(component.getByRole("menuitem", { name: "Delete" }))
      .toHaveAttribute("aria-disabled", "true");
    await expect.element(component.getByRole("tooltip", { name: DELETE_DENIED })).toBeVisible();
    await expect
      .element(component.getByRole("menuitem", { name: "Edit" }))
      .not.toHaveAttribute("aria-disabled");
  });

  it("refuses converting a node the user cannot delete", async () => {
    // GIVEN
    const component = await openMenu(permissionForNode({ delete: "DENY" }));

    // WHEN
    await component.getByRole("menuitem", { name: "Convert object type" }).hover();

    // THEN
    await expect
      .element(component.getByRole("menuitem", { name: "Convert object type" }))
      .toHaveAttribute("aria-disabled", "true");
    await expect.element(component.getByRole("tooltip", { name: DELETE_DENIED })).toBeVisible();
  });

  it("lets the user convert a node they can delete but not update", async () => {
    // WHEN
    const component = await openMenu(permissionForNode({ update: "DENY" }));

    // THEN
    await expect
      .element(component.getByRole("menuitem", { name: "Convert object type" }))
      .not.toHaveAttribute("aria-disabled");
    await expect
      .element(component.getByRole("menuitem", { name: "Edit" }))
      .toHaveAttribute("aria-disabled", "true");
  });

  it("follows the groups of the node, not its update decision, for Groups", async () => {
    // WHEN
    const component = await openMenu(
      permissionForNode({
        update: "DENY",
        fields: [{ field: "member_of_groups", update: "ALLOW" }],
      })
    );

    // THEN
    await expect
      .element(component.getByRole("menuitem", { name: "Groups" }))
      .not.toHaveAttribute("aria-disabled");
  });

  it("refuses Groups when the user cannot change the groups of a node they can update", async () => {
    // WHEN
    const component = await openMenu(
      permissionForNode({ fields: [{ field: "member_of_groups", update: "DENY" }] })
    );

    // THEN
    await expect
      .element(component.getByRole("menuitem", { name: "Groups" }))
      .toHaveAttribute("aria-disabled", "true");
    await expect
      .element(component.getByRole("menuitem", { name: "Edit" }))
      .not.toHaveAttribute("aria-disabled");
  });

  it("follows the kind decisions when Infrahub returned none for the node", async () => {
    // WHEN
    const component = await openMenu(generatePermission({ delete: false }));

    // THEN
    for (const name of ["Edit", "Groups"]) {
      await expect
        .element(component.getByRole("menuitem", { name }))
        .not.toHaveAttribute("aria-disabled");
    }
    for (const name of ["Convert object type", "Delete"]) {
      await expect
        .element(component.getByRole("menuitem", { name }))
        .toHaveAttribute("aria-disabled", "true");
    }
  });
});

describe("DetailsButtons", () => {
  it("explains on the Edit button that the user cannot update this node", async () => {
    // GIVEN
    const component = await render(
      <DetailsButtons
        schema={deviceSchema}
        objectDetailsData={device}
        permission={permissionForNode({ update: "DENY" })}
      />
    );
    await initPointerTracking(component.locator);

    // WHEN
    await component.getByTestId("edit-button").hover();

    // THEN
    await expect
      .element(component.getByTestId("edit-button"))
      .toHaveAttribute("aria-disabled", "true");
    await expect.element(component.getByRole("tooltip", { name: UPDATE_DENIED })).toBeVisible();
  });

  it("lets the user edit a node that allows it", async () => {
    // WHEN
    const component = await render(
      <DetailsButtons
        schema={deviceSchema}
        objectDetailsData={device}
        permission={permissionForNode({})}
      />
    );

    // THEN
    await expect.element(component.getByTestId("edit-button")).not.toHaveAttribute("aria-disabled");
  });
});
