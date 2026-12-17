import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { cleanup } from "vitest-browser-react";

import { store } from "@/shared/stores";

import { createObject } from "@/entities/nodes/object/domain/use-cases/create-object";
import { updateObject } from "@/entities/nodes/object/domain/use-cases/update-object";
import { getRelationships } from "@/entities/nodes/relationships/domain/use-cases/get-relationships";
import {
  genericSchemasAtom,
  namespacesAtom,
  nodeSchemasAtom,
  profileSchemasAtom,
  templateSchemasAtom,
} from "@/entities/schema/stores/schema.atom";

import { render } from "../../../../tests/components/render";
import {
  generateNodeAttributeWithMetadata,
  generateRelationshipNode,
} from "../../../../tests/fake/node";
import {
  generateEnterpriseObjectPermissionSchema,
  generateObjectPermissionObject,
  generateObjectPermissionSchema,
  INFRA_NAMESPACE,
} from "../../../../tests/fake/object-permission";
import {
  generateGenericSchema,
  generateNodeSchema,
  generateProfileSchema,
  generateTemplateSchema,
} from "../../../../tests/fake/schema";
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

const APPLIES_TO_DESCRIPTIONS = [
  "Every node of the kind, whatever its owners. Existing permissions use this.",
  "Nodes whose owners include the account or one of its account groups.",
  "Nodes that no account or account group owns.",
];

const DCIM_NAMESPACE = { name: "Dcim", user_editable: true };

const DCIM_DEVICE = generateNodeSchema({
  kind: "DcimDevice",
  name: "Device",
  namespace: "Dcim",
  label: "Device",
});

const savedPermission = {
  id: "permission-id",
  display_label: "object:Infra:Device:delete:deny",
  __typename: "CoreObjectPermission",
};

describe("ObjectPermissionForm", () => {
  beforeEach(() => {
    store.set(nodeSchemasAtom, [
      generateObjectPermissionSchema(),
      generateNodeSchema({
        kind: "InfraDevice",
        name: "Device",
        namespace: "Infra",
        label: "Device",
      }),
    ]);
    store.set(genericSchemasAtom, [generateGenericSchema()]);
    store.set(profileSchemasAtom, [generateProfileSchema()]);
    store.set(templateSchemasAtom, [generateTemplateSchema()]);
    store.set(namespacesAtom, [INFRA_NAMESPACE, DCIM_NAMESPACE]);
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
    store.set(genericSchemasAtom, []);
    store.set(profileSchemasAtom, []);
    store.set(templateSchemasAtom, []);
    store.set(namespacesAtom, []);
    vi.resetAllMocks();
  });

  test("a new permission opens on the schema's default action and decision, with each decision explained", async () => {
    // GIVEN
    const currentObject = undefined;

    // WHEN
    const component = await render(<ObjectPermissionForm currentObject={currentObject} />);

    // THEN
    await expect
      .element(component.getByRole("combobox", { name: "Action *" }))
      .toHaveTextContent("any");
    await expect
      .element(component.getByRole("radio", { name: "Allow in all branches" }))
      .toBeChecked();
    for (const description of DECISION_DESCRIPTIONS) {
      await expect.element(component.getByText(description)).toBeVisible();
    }
  });

  test("an existing permission opens with its stored values", async () => {
    // GIVEN
    const currentObject = generateObjectPermissionObject();

    // WHEN
    const component = await render(<ObjectPermissionForm currentObject={currentObject} />);

    // THEN
    await expect
      .element(component.getByRole("button", { name: /Namespace$/ }))
      .toHaveTextContent("Infra");
    // The kind's namespace shows as a badge right after its label.
    await expect
      .element(component.getByRole("button", { name: /Kind$/ }))
      .toHaveTextContent("DeviceInfra");
    await expect
      .element(component.getByRole("combobox", { name: "Action *" }))
      .toHaveTextContent("update");
    await expect.element(component.getByRole("radio", { name: "Deny everywhere" })).toBeChecked();
    await expect.element(component.getByText("Administrator")).toBeVisible();
  });

  test("saving a new permission sends the user's choices and confirms the save", async () => {
    // GIVEN
    const onSuccess = vi.fn();
    const component = await render(<ObjectPermissionForm onSuccess={onSuccess} />);
    await component.getByRole("button", { name: /Namespace$/ }).click();
    await component.getByRole("option", { name: "Infra", exact: true }).click();
    await component.getByRole("button", { name: /Kind$/ }).click();
    await component.getByRole("option", { name: /^Device/ }).click();
    await component.getByRole("combobox", { name: "Action *" }).click();
    await component.getByRole("option", { name: "delete", exact: true }).click();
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
    await component.getByRole("button", { name: /Namespace$/ }).click();
    await component.getByRole("option", { name: "All namespaces" }).click();
    await component.getByRole("button", { name: /Kind$/ }).click();
    await component.getByRole("option", { name: "All kinds" }).click();
    await component.getByRole("combobox", { name: "Action *" }).click();
    await component.getByRole("option", { name: "view", exact: true }).click();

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

  test("a stored action that the schema does not offer still shows", async () => {
    // GIVEN
    const currentObject = generateObjectPermissionObject({
      action: generateNodeAttributeWithMetadata({ value: "hand_over" }),
    });

    // WHEN
    const component = await render(<ObjectPermissionForm currentObject={currentObject} />);

    // THEN
    await expect
      .element(component.getByRole("combobox", { name: "Action *" }))
      .toHaveTextContent("hand_over");
  });

  test("a new permission covers all nodes by default, with each choice explained", async () => {
    // GIVEN
    store.set(nodeSchemasAtom, [generateEnterpriseObjectPermissionSchema()]);

    // WHEN
    const component = await render(<ObjectPermissionForm />);

    // THEN
    await expect.element(component.getByRole("radio", { name: "All nodes" })).toBeChecked();
    for (const description of APPLIES_TO_DESCRIPTIONS) {
      await expect.element(component.getByText(description)).toBeVisible();
    }
  });

  test("a new permission can be limited to the nodes that the user's groups own", async () => {
    // GIVEN
    store.set(nodeSchemasAtom, [generateEnterpriseObjectPermissionSchema()]);
    const component = await render(<ObjectPermissionForm />);
    await component.getByRole("button", { name: /Namespace$/ }).click();
    await component.getByRole("option", { name: "All namespaces" }).click();
    await component.getByRole("button", { name: /Kind$/ }).click();
    await component.getByRole("option", { name: "All kinds" }).click();
    await component.getByText("Nodes their groups own").click();

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect
      .poll(() => createObject)
      .toHaveBeenCalledWith(
        expect.objectContaining({
          data: {
            namespace: { value: "*" },
            name: { value: "*" },
            applies_to: { value: "owned_objects" },
          },
        })
      );
  });

  test("the limit of an existing permission can be removed", async () => {
    // GIVEN
    store.set(nodeSchemasAtom, [generateEnterpriseObjectPermissionSchema()]);
    const component = await render(
      <ObjectPermissionForm
        currentObject={generateObjectPermissionObject({
          applies_to: generateNodeAttributeWithMetadata({ value: "objects_without_owners" }),
        })}
      />
    );
    await expect
      .element(component.getByRole("radio", { name: "Nodes without owners" }))
      .toBeChecked();
    await component.getByText("All nodes").click();

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect
      .poll(() => updateObject)
      .toHaveBeenCalledWith(
        expect.objectContaining({
          data: expect.objectContaining({ applies_to: { value: "all_objects" } }),
        })
      );
  });

  test("a permission can still be created when the schema has no nodes to limit it to", async () => {
    // GIVEN
    store.set(nodeSchemasAtom, [generateObjectPermissionSchema()]);

    // WHEN
    const component = await render(<ObjectPermissionForm />);

    // THEN
    await expect.element(component.getByRole("radiogroup", { name: "Decision" })).toBeVisible();
    await expect
      .element(component.getByRole("radiogroup", { name: "Applies to" }))
      .not.toBeInTheDocument();
  });

  test("a permission needs a namespace and a kind", async () => {
    // GIVEN
    const component = await render(<ObjectPermissionForm />);

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect.poll(() => component.getByText("Required").elements().length).toBe(2);
    expect(createObject).not.toHaveBeenCalled();
  });

  test("picking a kind also settles the missing namespace", async () => {
    // GIVEN
    const component = await render(<ObjectPermissionForm />);
    await component.getByRole("button", { name: "Save" }).click();
    await expect.poll(() => component.getByText("Required").elements().length).toBe(2);
    await component.getByRole("button", { name: /Kind$/ }).click();

    // WHEN
    await component.getByRole("option", { name: /^Device/ }).click();

    // THEN
    await expect.poll(() => component.getByText("Required").elements().length).toBe(0);
  });

  test("without a namespace, kinds that share a name are told apart by their namespace", async () => {
    // GIVEN
    store.set(nodeSchemasAtom, (nodes) => [...nodes, DCIM_DEVICE]);
    const component = await render(<ObjectPermissionForm />);
    await component.getByRole("button", { name: /Kind$/ }).click();
    await component.getByRole("option", { name: "Device Dcim" }).click();

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect
      .poll(() => createObject)
      .toHaveBeenCalledWith(
        expect.objectContaining({
          data: expect.objectContaining({
            namespace: { value: "Dcim" },
            name: { value: "Device" },
          }),
        })
      );
  });

  test("under every namespace, kinds that share a name are one choice that covers them all", async () => {
    // GIVEN
    store.set(nodeSchemasAtom, (nodes) => [...nodes, DCIM_DEVICE]);
    const component = await render(<ObjectPermissionForm />);
    await component.getByRole("button", { name: /Namespace$/ }).click();
    await component.getByRole("option", { name: "All namespaces" }).click();
    await component.getByRole("button", { name: /Kind$/ }).click();
    await component.getByRole("option", { name: /^Device/ }).click();

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect
      .poll(() => createObject)
      .toHaveBeenCalledWith(
        expect.objectContaining({
          data: expect.objectContaining({ namespace: { value: "*" }, name: { value: "Device" } }),
        })
      );
  });

  test("a profile picked in its namespace is not mistaken for the kind it belongs to", async () => {
    // GIVEN
    store.set(nodeSchemasAtom, (nodes) => [...nodes, generateNodeSchema({ kind: "BuiltinTag" })]);
    const component = await render(
      <ObjectPermissionForm
        currentObject={generateObjectPermissionObject({
          namespace: generateNodeAttributeWithMetadata({ value: "Profile" }),
          name: generateNodeAttributeWithMetadata({ value: "*" }),
        })}
      />
    );
    await component.getByRole("button", { name: /Kind$/ }).click();
    await component.getByRole("option", { name: /^Profile Tag/ }).click();

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect
      .poll(() => updateObject)
      .toHaveBeenCalledWith(
        expect.objectContaining({
          data: expect.objectContaining({ name: { value: "BuiltinTag" } }),
        })
      );
  });

  test.each([
    { type: "generic", label: /^Interface/, namespace: "Infra", name: "Interface" },
    { type: "profile", label: /^Profile Tag/, namespace: "Profile", name: "BuiltinTag" },
    { type: "template", label: /^Object template Tag/, namespace: "Template", name: "BuiltinTag" },
  ])("a permission can cover a $type", async ({ label, namespace, name }) => {
    // GIVEN
    const component = await render(<ObjectPermissionForm />);
    await component.getByRole("button", { name: /Kind$/ }).click();
    await component.getByRole("option", { name: label }).click();

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect
      .poll(() => createObject)
      .toHaveBeenCalledWith(
        expect.objectContaining({
          data: expect.objectContaining({ namespace: { value: namespace }, name: { value: name } }),
        })
      );
  });

  test("narrowing a permission on a generic to its namespace keeps the generic", async () => {
    // GIVEN
    const component = await render(
      <ObjectPermissionForm
        currentObject={generateObjectPermissionObject({
          namespace: generateNodeAttributeWithMetadata({ value: "*" }),
          name: generateNodeAttributeWithMetadata({ value: "Interface" }),
        })}
      />
    );
    await component.getByRole("button", { name: /Namespace$/ }).click();

    // WHEN
    await component.getByRole("option", { name: "Infra", exact: true }).click();

    // THEN
    await expect
      .element(component.getByRole("button", { name: /Kind$/ }))
      .toHaveTextContent("InterfaceInfra");
  });

  test("a namespace that lacks the chosen kind clears the kind", async () => {
    // GIVEN
    const component = await render(
      <ObjectPermissionForm currentObject={generateObjectPermissionObject()} />
    );
    await component.getByRole("button", { name: /Namespace$/ }).click();

    // WHEN
    await component.getByRole("option", { name: "Dcim" }).click();

    // THEN
    // An empty select is named by its label alone.
    await expect
      .element(component.getByRole("button", { name: "Kind", exact: true }))
      .toBeVisible();
  });

  test("every namespace keeps the chosen kind", async () => {
    // GIVEN
    const component = await render(
      <ObjectPermissionForm currentObject={generateObjectPermissionObject()} />
    );
    await component.getByRole("button", { name: /Namespace$/ }).click();

    // WHEN
    await component.getByRole("option", { name: "All namespaces" }).click();

    // THEN
    await expect
      .element(component.getByRole("button", { name: /Kind$/ }))
      .toHaveTextContent("Device");
  });

  test("the kind list offers every kind of a namespace found by the namespace's name", async () => {
    // GIVEN
    const component = await render(<ObjectPermissionForm />);
    await component.getByRole("button", { name: /Kind$/ }).click();

    // WHEN
    await component.getByRole("searchbox").fill("infra");

    // THEN
    await expect
      .poll(() => component.getByRole("option", { name: "All kinds" }).elements().length)
      .toBe(0);
    await expect.element(component.getByRole("option", { name: /^Device/ })).toBeVisible();
  });

  test("a stored kind that the schema no longer has shows as stored", async () => {
    // GIVEN
    const currentObject = generateObjectPermissionObject({
      name: generateNodeAttributeWithMetadata({ value: "Circuit" }),
    });

    // WHEN
    const component = await render(<ObjectPermissionForm currentObject={currentObject} />);

    // THEN
    await expect
      .element(component.getByRole("button", { name: /Kind$/ }))
      .toHaveTextContent("Circuit");
  });

  test("a stored name equal to another kind's full name stays a separate choice", async () => {
    // GIVEN
    const currentObject = generateObjectPermissionObject({
      namespace: generateNodeAttributeWithMetadata({ value: "*" }),
      name: generateNodeAttributeWithMetadata({ value: "InfraDevice" }),
    });
    const component = await render(<ObjectPermissionForm currentObject={currentObject} />);

    // WHEN
    await component.getByRole("button", { name: /Kind$/ }).click();

    // THEN
    await expect
      .element(component.getByRole("option", { name: "InfraDevice", exact: true }))
      .toHaveAttribute("aria-selected", "true");
    await expect
      .element(component.getByRole("option", { name: /^Device/ }))
      .toHaveAttribute("aria-selected", "false");
  });

  test("editing a permission on one kind in every namespace keeps its namespace", async () => {
    // GIVEN
    const onSuccess = vi.fn();
    const component = await render(
      <ObjectPermissionForm
        currentObject={generateObjectPermissionObject({
          namespace: generateNodeAttributeWithMetadata({ value: "*" }),
        })}
        onSuccess={onSuccess}
      />
    );
    await component.getByText("Allow on other branches").click();

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect.poll(() => onSuccess).toHaveBeenCalledWith(savedPermission);
    expect(updateObject).toHaveBeenCalledWith(
      expect.objectContaining({
        data: expect.not.objectContaining({ namespace: expect.anything() }),
      })
    );
  });

  test("saving an existing permission sends only what changed", async () => {
    // GIVEN
    const onSuccess = vi.fn();
    const component = await render(
      <ObjectPermissionForm
        currentObject={generateObjectPermissionObject()}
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
});
