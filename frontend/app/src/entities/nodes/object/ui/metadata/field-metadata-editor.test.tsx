import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { userEvent } from "vitest/browser";
import { cleanup } from "vitest-browser-react";

import { NodeForm } from "@/shared/components/form/node-form";
import { store } from "@/shared/stores";

import type { NodeFieldsWithMetadata } from "@/entities/nodes/object/domain/model/node";
import type { Ownership } from "@/entities/nodes/object/domain/model/node-metadata";
import { createObject } from "@/entities/nodes/object/domain/use-cases/create-object";
import type { ProfileData } from "@/entities/nodes/profiles/domain/model/profile";
import { getRelationships } from "@/entities/nodes/relationships/domain/use-cases/get-relationships";
import { getNumberPools } from "@/entities/resource-manager/domain/use-cases/get-number-pools";
import {
  genericSchemasAtom,
  namespacesAtom,
  nodeSchemasAtom,
} from "@/entities/schema/stores/schema.atom";

import { render } from "../../../../../../tests/components/render";
import { initPointerTracking } from "../../../../../../tests/components/utils";
import {
  generateNodeAttributeWithMetadata,
  generateRelationshipNode,
} from "../../../../../../tests/fake/node";
import {
  generateAttributeSchema,
  generateNodeSchema,
  generateRelationshipSchema,
} from "../../../../../../tests/fake/schema";

vi.mock("@/entities/nodes/object/domain/use-cases/create-object");
vi.mock("@/entities/nodes/relationships/domain/use-cases/get-relationships");
vi.mock("@/entities/resource-manager/domain/use-cases/get-number-pools");

const owner = (id: string, display_label: string) =>
  generateRelationshipNode({ id, display_label, __typename: "CoreAccountGroup" });

const NETOPS = owner("group-netops", "NetOps");
const ARCHITECTURE = owner("group-architecture", "Architecture");
const OPERATIONS = owner("group-operations", "Operations");
const SECURITY = owner("group-security", "Security");
const FINANCE = owner("group-finance", "Finance");
const CRM = generateRelationshipNode({
  id: "account-crm",
  display_label: "CRM Synchronization",
  __typename: "CoreAccount",
});
const PROFILE_NODE = generateRelationshipNode({
  id: "profile-core",
  display_label: "core-router-profile",
  __typename: "ProfileTestDevice",
});

const ownOwners = (...nodes: Array<ReturnType<typeof owner>>): Ownership => ({
  status: "has-owners",
  origin: { from: "self" },
  owners: { nodes, deletedIds: [] },
});

const deviceSchema = generateNodeSchema({
  kind: "TestDevice",
  name: "Device",
  namespace: "Test",
  attributes: [
    generateAttributeSchema({ name: "description", label: "Description", optional: true }),
  ],
  relationships: [],
});

const accountGroupSchema = generateNodeSchema({
  kind: "CoreAccountGroup",
  name: "AccountGroup",
  namespace: "Core",
});

const accountSchema = generateNodeSchema({
  kind: "CoreAccount",
  name: "Account",
  namespace: "Core",
});

const profileSchema = generateNodeSchema({
  kind: "ProfileTestDevice",
  name: "TestDevice",
  namespace: "Profile",
});

const lineageSchemas = [accountGroupSchema, accountSchema, profileSchema];

const metadataButtonOf = (component: Awaited<ReturnType<typeof render>>, fieldName: string) =>
  component.getByTestId(`field-metadata-${fieldName}`);

const iconColorsOf = (component: Awaited<ReturnType<typeof render>>, fieldName: string) => {
  const [ownersIcon, sourcesIcon] = metadataButtonOf(component, fieldName)
    .element()
    .querySelectorAll("svg");
  return [ownersIcon, sourcesIcon].map((icon) => (icon ? getComputedStyle(icon).color : null));
};

const isBefore = (first: Element, second: Element) => {
  const elementsInOrder = [...document.querySelectorAll("*")];
  return elementsInOrder.indexOf(first) < elementsInOrder.indexOf(second);
};

const hoverDescriptionMetadataButton = async (component: Awaited<ReturnType<typeof render>>) => {
  await initPointerTracking(component.getByText("Description", { exact: true }));
  await metadataButtonOf(component, "description").hover();
};

const editForm = (currentObject: NodeFieldsWithMetadata, schema = deviceSchema) =>
  render(<NodeForm schema={schema} currentObject={currentObject} isUpdate onSubmit={vi.fn()} />);

describe("FieldMetadataEditor in the object form", () => {
  beforeEach(() => {
    store.set(nodeSchemasAtom, [...lineageSchemas, deviceSchema]);
    store.set(genericSchemasAtom, []);
    vi.mocked(createObject).mockResolvedValue({ id: "device-1", __typename: "TestDevice" });
    vi.mocked(getNumberPools).mockResolvedValue([]);
    vi.mocked(getRelationships).mockImplementation(async ({ peer }) =>
      peer === "LineageSource" ? [CRM] : [NETOPS, ARCHITECTURE]
    );
  });

  afterEach(async () => {
    // The form throws when its schema is missing, so it must be unmounted before the schemas are cleared.
    await cleanup();
    store.set(nodeSchemasAtom, []);
    store.set(namespacesAtom, []);
    vi.resetAllMocks();
  });

  test("a new field opens closed, with a metadata button that says owners are inherited", async () => {
    // GIVEN
    const schema = deviceSchema;

    // WHEN
    const component = await render(<NodeForm schema={schema} />);

    // THEN
    await expect
      .element(metadataButtonOf(component, "description"))
      .toHaveAttribute("aria-expanded", "false");
    await expect
      .element(metadataButtonOf(component, "description"))
      .toHaveAccessibleDescription("Description: inherited owners");
    await expect
      .element(component.getByRole("button", { name: "Owners", exact: true }))
      .not.toBeInTheDocument();
  });

  test("an edited field counts the owners and sources it holds itself", async () => {
    // GIVEN
    const currentObject: NodeFieldsWithMetadata = {
      description: generateNodeAttributeWithMetadata({
        value: "Edge router",
        ownership: ownOwners(NETOPS, ARCHITECTURE),
        sources: { nodes: [CRM], deletedIds: [] },
      }),
    };

    // WHEN
    const component = await editForm(currentObject);

    // THEN
    await expect
      .element(metadataButtonOf(component, "description"))
      .toHaveAttribute("aria-expanded", "false");
    await expect
      .element(metadataButtonOf(component, "description"))
      .toHaveAccessibleDescription("Description: 2 owners, 1 source");
  });

  test("an edited field says whether its owners are its own or inherited", async () => {
    // GIVEN
    const schema = generateNodeSchema({
      kind: "TestDevice",
      name: "Device",
      namespace: "Test",
      attributes: ["from_object", "from_profile", "no_owner", "on_branch"].map((name) =>
        generateAttributeSchema({ name, label: name, optional: true })
      ),
      relationships: [],
    });
    const currentObject: NodeFieldsWithMetadata = {
      from_object: generateNodeAttributeWithMetadata({
        ownership: {
          status: "has-owners",
          origin: { from: "object" },
          owners: { nodes: [NETOPS, ARCHITECTURE], deletedIds: [] },
        },
      }),
      from_profile: generateNodeAttributeWithMetadata({
        ownership: { status: "no-owner", origin: { from: "profile", node: PROFILE_NODE } },
      }),
      no_owner: generateNodeAttributeWithMetadata({
        ownership: { status: "no-owner", origin: { from: "self" } },
      }),
      on_branch: generateNodeAttributeWithMetadata({ ownership: null }),
    };

    // WHEN
    const component = await editForm(currentObject, schema);

    // THEN
    await expect
      .element(metadataButtonOf(component, "from_object"))
      .toHaveAccessibleDescription("from_object: 2 inherited owners");
    await expect
      .element(metadataButtonOf(component, "from_profile"))
      .toHaveAccessibleDescription("from_profile: no owner, inherited");
    await expect
      .element(metadataButtonOf(component, "no_owner"))
      .toHaveAccessibleDescription("no_owner: no owner");
    await expect
      .element(metadataButtonOf(component, "on_branch"))
      .toHaveAccessibleDescription("on_branch: inherited owners");
  });

  test("a field whose owners and sources were deleted still counts them", async () => {
    // GIVEN
    const currentObject: NodeFieldsWithMetadata = {
      description: generateNodeAttributeWithMetadata({
        ownership: {
          status: "has-owners",
          origin: { from: "self" },
          owners: { nodes: [], deletedIds: ["deleted-owner"] },
        },
        sources: { nodes: [], deletedIds: ["deleted-source"] },
      }),
    };

    // WHEN
    const component = await editForm(currentObject);

    // THEN
    await expect
      .element(metadataButtonOf(component, "description"))
      .toHaveAccessibleDescription("Description: 1 owner, 1 source");
  });

  test("the tooltip lists the field's own owners and its sources", async () => {
    // GIVEN
    const currentObject: NodeFieldsWithMetadata = {
      description: generateNodeAttributeWithMetadata({
        ownership: ownOwners(NETOPS, ARCHITECTURE, OPERATIONS, SECURITY, FINANCE),
        sources: { nodes: [CRM], deletedIds: [] },
      }),
    };
    const component = await editForm(currentObject);

    // WHEN
    await hoverDescriptionMetadataButton(component);

    // THEN
    await expect
      .element(component.getByRole("tooltip"))
      .toHaveTextContent(
        "OwnersNetOpsArchitectureOperationsSecurity+1 moreSourcesCRM Synchronization"
      );
  });

  test("the tooltip says where inherited owners come from", async () => {
    // GIVEN
    const currentObject: NodeFieldsWithMetadata = {
      description: generateNodeAttributeWithMetadata({
        ownership: {
          status: "has-owners",
          origin: { from: "profile", node: PROFILE_NODE },
          owners: { nodes: [OPERATIONS], deletedIds: [] },
        },
      }),
    };
    const component = await editForm(currentObject);

    // WHEN
    await hoverDescriptionMetadataButton(component);

    // THEN
    await expect
      .element(component.getByRole("tooltip"))
      .toHaveTextContent("OwnersFrom core-router-profileOperationsSourcesNone");
  });

  test("the tooltip shows None for a field set to no owner", async () => {
    // GIVEN
    const currentObject: NodeFieldsWithMetadata = {
      description: generateNodeAttributeWithMetadata({
        ownership: { status: "no-owner", origin: { from: "self" } },
        sources: { nodes: [CRM], deletedIds: [] },
      }),
    };
    const component = await editForm(currentObject);

    // WHEN
    await hoverDescriptionMetadataButton(component);

    // THEN
    await expect
      .element(component.getByRole("tooltip"))
      .toHaveTextContent("OwnersNoneSourcesCRM Synchronization");
  });

  test("the tooltip of an empty field says its owners are inherited", async () => {
    // GIVEN
    const component = await render(<NodeForm schema={deviceSchema} />);

    // WHEN
    await hoverDescriptionMetadataButton(component);

    // THEN
    await expect
      .element(component.getByRole("tooltip"))
      .toHaveTextContent("OwnersInheritedSourcesNone");
  });

  test("the tooltip shows deleted owners and sources", async () => {
    // GIVEN
    const currentObject: NodeFieldsWithMetadata = {
      description: generateNodeAttributeWithMetadata({
        ownership: {
          status: "has-owners",
          origin: { from: "self" },
          owners: { nodes: [NETOPS], deletedIds: ["deleted-owner"] },
        },
        sources: { nodes: [], deletedIds: ["deleted-source"] },
      }),
    };
    const component = await editForm(currentObject);

    // WHEN
    await hoverDescriptionMetadataButton(component);

    // THEN
    await expect
      .element(component.getByRole("tooltip"))
      .toHaveTextContent("OwnersNetOps1 deletedSources1 deleted");
  });

  test("an opened field shows only the picked choice for inherited owners", async () => {
    // GIVEN
    const currentObject: NodeFieldsWithMetadata = {
      description: generateNodeAttributeWithMetadata({
        ownership: {
          status: "has-owners",
          origin: { from: "profile", node: PROFILE_NODE },
          owners: { nodes: [OPERATIONS], deletedIds: ["deleted-group"] },
        },
      }),
    };
    const component = await editForm(currentObject);

    // WHEN
    await metadataButtonOf(component, "description").click();

    // THEN
    await expect
      .element(component.getByRole("button", { name: "Owners", exact: true }))
      .toHaveTextContent("OwnersInherited");
  });

  test("opening a field shows its owners and sources under the control", async () => {
    // GIVEN
    const currentObject: NodeFieldsWithMetadata = {
      description: generateNodeAttributeWithMetadata({ ownership: ownOwners(NETOPS) }),
    };
    const component = await editForm(currentObject);

    // WHEN
    await metadataButtonOf(component, "description").click();

    // THEN
    const ownersRow = component.getByRole("button", { name: "Owners", exact: true });
    await expect
      .element(metadataButtonOf(component, "description"))
      .toHaveAttribute("aria-expanded", "true");
    await expect.element(ownersRow).toHaveAccessibleDescription("NetOps");
    const input = component.getByRole("textbox", { name: "Description" }).element();
    expect(isBefore(input, ownersRow.element())).toBe(true);
  });

  test("a field with owners can be closed again", async () => {
    // GIVEN
    const currentObject: NodeFieldsWithMetadata = {
      description: generateNodeAttributeWithMetadata({ ownership: ownOwners(NETOPS) }),
    };
    const component = await editForm(currentObject);
    await metadataButtonOf(component, "description").click();

    // WHEN
    await metadataButtonOf(component, "description").click();

    // THEN
    await expect
      .element(metadataButtonOf(component, "description"))
      .toHaveAttribute("aria-expanded", "false");
  });

  test("changing a field's owners marks only its owners as changed", async () => {
    // GIVEN
    const currentObject: NodeFieldsWithMetadata = {
      description: generateNodeAttributeWithMetadata({
        ownership: ownOwners(NETOPS),
        sources: { nodes: [CRM], deletedIds: [] },
      }),
    };
    const component = await editForm(currentObject);
    await metadataButtonOf(component, "description").click();
    await component.getByRole("button", { name: "Owners", exact: true }).click();

    // WHEN
    await component.getByRole("option", { name: "Architecture" }).click();
    await userEvent.keyboard("{Escape}");

    // THEN
    await expect
      .element(metadataButtonOf(component, "description"))
      .toHaveAccessibleDescription("Description: 2 owners, 1 source, changed");
    await expect
      .poll(() => {
        const [ownersColor, sourcesColor] = iconColorsOf(component, "description");
        return ownersColor !== sourcesColor;
      })
      .toBe(true);
  });

  test("setting a field's owners back to where they started removes the changed mark", async () => {
    // GIVEN
    const component = await render(<NodeForm schema={deviceSchema} />);
    await metadataButtonOf(component, "description").click();
    await component.getByRole("button", { name: "Owners", exact: true }).click();
    await component.getByRole("option", { name: "NetOps" }).click();

    // WHEN
    await component.getByRole("option", { name: "Inherited", exact: true }).click();
    await userEvent.keyboard("{Escape}");

    // THEN
    await expect
      .element(metadataButtonOf(component, "description"))
      .toHaveAccessibleDescription("Description: inherited owners");
  });

  test("a field's own owners do not count as inherited once the user picks inherited owners", async () => {
    // GIVEN
    const currentObject: NodeFieldsWithMetadata = {
      description: generateNodeAttributeWithMetadata({ ownership: ownOwners(NETOPS) }),
    };
    const component = await editForm(currentObject);
    await metadataButtonOf(component, "description").click();
    await component.getByRole("button", { name: "Owners", exact: true }).click();

    // WHEN
    await component.getByRole("option", { name: "Inherited", exact: true }).click();
    await userEvent.keyboard("{Escape}");
    await hoverDescriptionMetadataButton(component);

    // THEN
    await expect
      .element(metadataButtonOf(component, "description"))
      .toHaveAccessibleDescription("Description: inherited owners, changed");
    await expect
      .element(component.getByRole("tooltip"))
      .toHaveTextContent("OwnersInheritedSourcesNone");
  });

  test("saving a new object sends the owners and sources of a field with its value", async () => {
    // GIVEN
    const component = await render(<NodeForm schema={deviceSchema} />);
    await metadataButtonOf(component, "description").click();
    await component.getByRole("button", { name: "Owners", exact: true }).click();
    await component.getByRole("option", { name: "NetOps" }).click();
    await userEvent.keyboard("{Escape}");
    await component.getByRole("button", { name: "Sources", exact: true }).click();
    await component.getByRole("option", { name: "CRM Synchronization" }).click();
    await userEvent.keyboard("{Escape}");
    await component.getByRole("textbox", { name: "Description" }).fill("Edge router");

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect
      .poll(() => createObject)
      .toHaveBeenCalledWith(
        expect.objectContaining({
          data: {
            description: {
              value: "Edge router",
              owners: [{ id: "group-netops" }],
              sources: [{ id: "account-crm" }],
            },
          },
        })
      );
  });

  test("saving a new object sends only the owners of a field whose value is left empty", async () => {
    // GIVEN
    const component = await render(<NodeForm schema={deviceSchema} />);
    await metadataButtonOf(component, "description").click();
    await component.getByRole("button", { name: "Owners", exact: true }).click();
    await component.getByRole("option", { name: "NetOps" }).click();
    await userEvent.keyboard("{Escape}");

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect
      .poll(() => createObject)
      .toHaveBeenCalledWith(
        expect.objectContaining({ data: { description: { owners: [{ id: "group-netops" }] } } })
      );
  });

  test("the metadata button sits on the label line after the title and its description, before the badge", async () => {
    // GIVEN
    const schema = generateNodeSchema({
      kind: "TestDevice",
      name: "Device",
      namespace: "Test",
      attributes: [
        generateAttributeSchema({
          name: "description",
          label: "Description",
          optional: true,
          description: "Shown to operators",
        }),
      ],
      relationships: [],
    });
    const profiles: ProfileData[] = [
      { ...PROFILE_NODE, description: { value: "From the profile" } },
    ];

    // WHEN
    const component = await render(<NodeForm schema={schema} profiles={profiles} />);

    // THEN
    await expect.element(component.getByTestId("source-profile-badge")).toBeVisible();
    const title = component.getByText("Description", { exact: true }).element();
    const descriptionMark = component.getByRole("button", { name: "?" }).element();
    const metadataButton = metadataButtonOf(component, "description").element();
    const badge = component.getByTestId("source-profile-badge").element();
    expect([
      isBefore(title, descriptionMark),
      isBefore(descriptionMark, metadataButton),
      isBefore(metadataButton, badge),
    ]).toEqual([true, true, true]);
    expect(metadataButton.getBoundingClientRect().top).toBe(title.getBoundingClientRect().top);
  });

  test("a field made of several controls shows a single metadata button", async () => {
    // GIVEN
    const interfaceSchema = generateNodeSchema({
      kind: "TestInterface",
      name: "Interface",
      namespace: "Test",
      relationships: [
        generateRelationshipSchema({
          name: "device",
          label: "Device",
          peer: "TestDevice",
          kind: "Parent",
          cardinality: "one",
        }),
      ],
    });
    const cableSchema = generateNodeSchema({
      kind: "TestCable",
      name: "Cable",
      namespace: "Test",
      attributes: [],
      relationships: [
        generateRelationshipSchema({
          name: "endpoint",
          label: "Endpoint",
          peer: "TestInterface",
          cardinality: "one",
          optional: true,
        }),
      ],
    });
    store.set(nodeSchemasAtom, [...lineageSchemas, deviceSchema, interfaceSchema, cableSchema]);

    // WHEN
    const component = await render(<NodeForm schema={cableSchema} />);

    // THEN
    await expect.element(component.getByText("Device", { exact: true })).toBeVisible();
    expect(metadataButtonOf(component, "endpoint").elements()).toHaveLength(1);
  });

  test("a pool field shows its metadata button above its tabs", async () => {
    // GIVEN
    const addressSchema = generateNodeSchema({
      kind: "TestIPAddress",
      name: "IPAddress",
      namespace: "Test",
      inherit_from: ["BuiltinIPAddress"],
    });
    const deviceWithAddressSchema = generateNodeSchema({
      kind: "TestDevice",
      name: "Device",
      namespace: "Test",
      attributes: [],
      relationships: [
        generateRelationshipSchema({
          name: "address",
          label: "Address",
          peer: "TestIPAddress",
          cardinality: "one",
          optional: true,
        }),
      ],
    });
    store.set(nodeSchemasAtom, [...lineageSchemas, addressSchema, deviceWithAddressSchema]);

    // WHEN
    const component = await render(<NodeForm schema={deviceWithAddressSchema} />);

    // THEN
    const tabs = component.getByRole("tablist");
    await expect.element(tabs).toBeVisible();
    expect(metadataButtonOf(component, "address").elements()).toHaveLength(1);
    expect(isBefore(metadataButtonOf(component, "address").element(), tabs.element())).toBe(true);
  });

  test("a field with an error opens its owners and sources below the error", async () => {
    // GIVEN
    const schema = generateNodeSchema({
      kind: "TestDevice",
      name: "Device",
      namespace: "Test",
      attributes: [generateAttributeSchema({ name: "name", label: "Name", optional: false })],
      relationships: [],
    });
    const component = await render(<NodeForm schema={schema} />);
    await component.getByRole("button", { name: "Save" }).click();
    await expect.element(component.getByText("Required")).toBeVisible();

    // WHEN
    await metadataButtonOf(component, "name").click();

    // THEN
    const error = component.getByText("Required").element();
    const ownersRow = component.getByRole("button", { name: "Owners", exact: true });
    await expect.element(ownersRow).toBeVisible();
    expect(isBefore(error, ownersRow.element())).toBe(true);
    expect(createObject).not.toHaveBeenCalled();
  });

  test("a field's label still finds only its input", async () => {
    // GIVEN
    const currentObject: NodeFieldsWithMetadata = {
      description: generateNodeAttributeWithMetadata({ ownership: ownOwners(NETOPS) }),
    };

    // WHEN
    const component = await editForm(currentObject);

    // THEN
    await expect.element(metadataButtonOf(component, "description")).toBeVisible();
    expect(component.getByLabelText("Description").elements()).toEqual([
      component.getByRole("textbox", { name: "Description" }).element(),
    ]);
  });

  test("a field's label line holds only its title and description mark", async () => {
    // GIVEN
    const schema = deviceSchema;

    // WHEN
    const component = await render(<NodeForm schema={schema} />);

    // THEN
    await expect.element(metadataButtonOf(component, "description")).toBeVisible();
    const labelLine = metadataButtonOf(component, "description").element().closest("div");
    expect(labelLine?.textContent).toBe("Description?");
  });

  test("a form disables its metadata buttons and says why while it cannot save the metadata", async () => {
    // GIVEN
    const component = await render(
      <NodeForm
        schema={deviceSchema}
        metadataDisabledReason={(values) =>
          values.description?.value === "from a pool" ? "Taken from a pool" : undefined
        }
      />
    );
    await expect.element(metadataButtonOf(component, "description")).toBeVisible();

    // WHEN
    await component.getByRole("textbox", { name: "Description" }).fill("from a pool");

    // THEN
    await expect
      .element(metadataButtonOf(component, "description"))
      .toHaveAttribute("aria-disabled", "true");
    await expect
      .element(metadataButtonOf(component, "description"))
      .toHaveAccessibleDescription("Description: inherited owners. Taken from a pool");
  });

  test("a click on a disabled metadata button does not open the field once the metadata button is enabled again", async () => {
    // GIVEN
    const component = await render(
      <NodeForm
        schema={deviceSchema}
        metadataDisabledReason={(values) =>
          values.description?.value === "from a pool" ? "Taken from a pool" : undefined
        }
      />
    );
    await component.getByRole("textbox", { name: "Description" }).fill("from a pool");
    await metadataButtonOf(component, "description").click({ force: true });

    // WHEN
    await component.getByRole("textbox", { name: "Description" }).fill("Edge router");

    // THEN
    await expect
      .element(metadataButtonOf(component, "description"))
      .toHaveAttribute("aria-expanded", "false");
  });

  test("an open field closes when its metadata button is disabled", async () => {
    // GIVEN
    const component = await render(
      <NodeForm
        schema={deviceSchema}
        metadataDisabledReason={(values) =>
          values.description?.value === "from a pool" ? "Taken from a pool" : undefined
        }
      />
    );
    await metadataButtonOf(component, "description").click();
    await expect
      .element(component.getByRole("button", { name: "Owners", exact: true }))
      .toBeVisible();

    // WHEN
    await component.getByRole("textbox", { name: "Description" }).fill("from a pool");

    // THEN
    await expect
      .element(metadataButtonOf(component, "description"))
      .toHaveAttribute("aria-expanded", "false");
  });

  test("a field closed by its disabled metadata button stays closed once the metadata button is enabled again", async () => {
    // GIVEN
    const component = await render(
      <NodeForm
        schema={deviceSchema}
        metadataDisabledReason={(values) =>
          values.description?.value === "from a pool" ? "Taken from a pool" : undefined
        }
      />
    );
    await metadataButtonOf(component, "description").click();
    await component.getByRole("textbox", { name: "Description" }).fill("from a pool");
    await expect
      .element(metadataButtonOf(component, "description"))
      .toHaveAttribute("aria-disabled", "true");

    // WHEN
    await component.getByRole("textbox", { name: "Description" }).fill("Edge router");

    // THEN
    await expect
      .element(metadataButtonOf(component, "description"))
      .toHaveAttribute("aria-expanded", "false");
  });

  test("a form opened from a field shows none of that field's metadata", async () => {
    // GIVEN
    store.set(namespacesAtom, [{ name: "Test", user_editable: true }]);
    const schema = generateNodeSchema({
      kind: "TestDevice",
      name: "Device",
      namespace: "Test",
      attributes: [
        generateAttributeSchema({
          name: "status",
          label: "Status",
          kind: "Dropdown",
          optional: true,
          choices: [{ id: "active", name: "active", label: "Active", color: "", description: "" }],
        }),
      ],
    });
    const component = await render(<NodeForm schema={schema} />);
    await component.getByRole("combobox", { name: "Status" }).click();

    // WHEN
    await component.getByTestId("add-option-button").click();

    // THEN
    await expect.element(component.getByRole("textbox", { name: "Value" })).toBeVisible();
    expect(component.getByTestId("field-metadata-status").elements()).toHaveLength(1);
  });

  test("a field keeps its state when the form stops saving the metadata", async () => {
    // GIVEN
    const component = await render(
      <NodeForm
        schema={deviceSchema}
        metadataDisabledReason={(values) =>
          values.description?.value === "pooled" ? "Taken from a pool" : undefined
        }
      />
    );
    await component.getByRole("textbox", { name: "Description" }).click();

    // WHEN
    await userEvent.keyboard("pooled");

    // THEN
    await expect
      .element(metadataButtonOf(component, "description"))
      .toHaveAttribute("aria-disabled", "true");
    await expect.element(component.getByRole("textbox", { name: "Description" })).toHaveFocus();
  });

  test("a field the user cannot edit has no metadata button", async () => {
    // GIVEN
    const currentObject: NodeFieldsWithMetadata = {
      description: generateNodeAttributeWithMetadata({
        value: "Edge router",
        permissions: { edit: "DENY" },
      }),
    };

    // WHEN
    const component = await editForm(currentObject);

    // THEN
    await expect.element(component.getByRole("textbox", { name: "Description" })).toBeDisabled();
    await expect.element(metadataButtonOf(component, "description")).not.toBeInTheDocument();
  });
});
