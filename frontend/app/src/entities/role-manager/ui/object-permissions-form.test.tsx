import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { store } from "@/shared/stores";

import type { NodeFieldsWithMetadata } from "@/entities/nodes/object/domain/model/node";
import { useCreateObjectMutation } from "@/entities/nodes/object/ui/queries/create-object.mutation";
import { useUpdateObjectMutation } from "@/entities/nodes/object/ui/queries/update-object.mutation";
import { genericSchemasAtom, nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { render } from "../../../../tests/components/render";
import {
  generateAttributeSchema,
  generateNodeSchema,
  generateRelationshipSchema,
} from "../../../../tests/fake/schema";
import { ObjectPermissionForm } from "./object-permissions-form";

vi.mock("@/entities/nodes/object/ui/queries/create-object.mutation", () => ({
  useCreateObjectMutation: vi.fn(),
}));

vi.mock("@/entities/nodes/object/ui/queries/update-object.mutation", () => ({
  useUpdateObjectMutation: vi.fn(),
}));

const ALLOW_ALL = 6;

const objectPermissionSchema = generateNodeSchema({
  kind: "CoreObjectPermission",
  name: "ObjectPermission",
  namespace: "Core",
  label: "Object permission",
  attributes: [
    generateAttributeSchema({ name: "namespace", label: "Namespace", kind: "Text" }),
    generateAttributeSchema({ name: "name", label: "Name", kind: "Text" }),
    generateAttributeSchema({ name: "action", label: "Action", kind: "Text" }),
    generateAttributeSchema({
      name: "decision",
      label: "Decision",
      kind: "Number",
      default_value: ALLOW_ALL,
      description: "Decide to deny or allow the action.",
    }),
  ],
  relationships: [
    generateRelationshipSchema({
      name: "roles",
      label: "Roles",
      peer: "CoreAccountRole",
      cardinality: "many",
    }),
  ],
});

const userAttribute = (value: string | number) => ({
  value,
  is_default: false,
  is_from_profile: false,
  source: null,
});

const generateObjectPermission = (decision: Record<string, unknown>) =>
  ({
    id: "permission-id",
    __typename: "CoreObjectPermission",
    display_label: "object:Infra:Device:update",
    namespace: userAttribute("Infra"),
    name: userAttribute("Device"),
    action: userAttribute("update"),
    decision,
    roles: { edges: [] },
  }) as unknown as NodeFieldsWithMetadata;

describe("ObjectPermissionForm", () => {
  beforeEach(() => {
    store.set(nodeSchemasAtom, [objectPermissionSchema]);
    store.set(genericSchemasAtom, []);
    vi.mocked(useCreateObjectMutation).mockReturnValue({ mutateAsync: vi.fn() } as never);
    vi.mocked(useUpdateObjectMutation).mockReturnValue({ mutateAsync: vi.fn() } as never);
  });

  afterEach(() => {
    vi.resetAllMocks();
  });

  test("a new permission starts on the schema's default decision", async () => {
    // GIVEN
    const currentObject = undefined;

    // WHEN
    const component = await render(<ObjectPermissionForm currentObject={currentObject} />);

    // THEN
    await expect
      .element(component.getByRole("radio", { name: "Allow in all branches" }))
      .toBeChecked();
  });

  test("a permission whose decision is stored as the default shows the default decision", async () => {
    // GIVEN
    const currentObject = generateObjectPermission({
      value: ALLOW_ALL,
      is_default: true,
      is_from_profile: false,
      source: null,
    });

    // WHEN
    const component = await render(<ObjectPermissionForm currentObject={currentObject} />);

    // THEN
    await expect
      .element(component.getByRole("radio", { name: "Allow in all branches" }))
      .toBeChecked();
  });

  test("a permission shows its stored decision", async () => {
    // GIVEN
    const currentObject = generateObjectPermission(userAttribute(1));

    // WHEN
    const component = await render(<ObjectPermissionForm currentObject={currentObject} />);

    // THEN
    await expect.element(component.getByRole("radio", { name: "Deny everywhere" })).toBeChecked();
  });

  test("each decision card explains what the decision allows", async () => {
    // GIVEN
    const currentObject = undefined;

    // WHEN
    const component = await render(<ObjectPermissionForm currentObject={currentObject} />);

    // THEN
    await expect
      .element(component.getByText("Unless a narrower permission allows it"))
      .toBeVisible();
    await expect
      .element(component.getByText("Other branches need another permission"))
      .toBeVisible();
    await expect
      .element(component.getByText("Every branch except the default branch"))
      .toBeVisible();
    await expect
      .element(component.getByText("The default branch and every other branch"))
      .toBeVisible();
  });

  test("saving sends the decision the user picked", async () => {
    // GIVEN
    const mutateAsync = vi.fn();
    vi.mocked(useUpdateObjectMutation).mockReturnValue({ mutateAsync } as never);
    const component = await render(
      <ObjectPermissionForm currentObject={generateObjectPermission(userAttribute(1))} />
    );

    // WHEN
    await component.getByText("Allow on other branches").click();
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect.poll(() => mutateAsync).toHaveBeenCalled();
    expect(mutateAsync.mock.calls[0]![0]).toEqual({
      objectKind: "CoreObjectPermission",
      data: { id: "permission-id", decision: { value: 4 } },
    });
  });
});
