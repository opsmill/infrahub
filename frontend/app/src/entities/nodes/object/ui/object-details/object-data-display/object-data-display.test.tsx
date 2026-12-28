import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { page, userEvent } from "vitest/browser";

import { store } from "@/shared/stores";

import { CurrentBranchProvider } from "@/entities/branches/ui/current-branch-provider";
import type { NodeObjectWithMetadata } from "@/entities/nodes/object/domain/model/node";
import { getObjectsCount } from "@/entities/nodes/object/domain/use-cases/get-objects-count";
import { updateObject } from "@/entities/nodes/object/domain/use-cases/update-object";
import { getRelationships } from "@/entities/nodes/relationships/domain/use-cases/get-relationships";
import { hasGlobalPermission } from "@/entities/permission/domain/use-cases/has-global-permission";
import { nodeSchemasAtom, templateSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { renderOnWorkingBranch as render } from "../../../../../../../tests/components/render";
import { generateBranch } from "../../../../../../../tests/fake/branch";
import {
  generateFieldMetadata,
  generateNodeAttributeWithMetadata,
  generateRelationshipNodeWithMetadata,
} from "../../../../../../../tests/fake/node";
import {
  generateAttributeSchema,
  generateNodeSchema,
  generateRelationshipSchema,
  generateTemplateSchema,
} from "../../../../../../../tests/fake/schema";
import { ObjectDataDisplay } from "./object-data-display";

vi.mock("@/entities/permission/domain/use-cases/has-global-permission");
vi.mock("@/entities/nodes/object/domain/use-cases/update-object");
vi.mock("@/entities/nodes/object/domain/use-cases/get-objects-count");
vi.mock("@/entities/nodes/relationships/domain/use-cases/get-relationships");

describe("ObjectDataDisplay - showExtra filtering", () => {
  it("hides fields with display 'extra' by default", async () => {
    // GIVEN
    const schema = generateNodeSchema({
      attributes: [
        generateAttributeSchema({
          name: "name",
          label: "Name",
          display: "default",
          order_weight: 1000,
        }),
        generateAttributeSchema({
          name: "description",
          label: "Description",
          display: "extra",
          order_weight: 2000,
        }),
      ],
      relationships: [],
    });

    const objectData: NodeObjectWithMetadata = {
      id: "test-1",
      display_label: "Test",
      __typename: "BuiltinTag",
      name: generateNodeAttributeWithMetadata({ value: "test" }),
      description: generateNodeAttributeWithMetadata({ value: "a desc" }),
    };

    // WHEN
    const component = await render(
      <ObjectDataDisplay objectSchema={schema} objectData={objectData} />
    );

    // THEN
    await expect.element(component.getByText("Name")).toBeVisible();
    await expect.element(component.baseElement).not.toMatchTextContent("Description");
  });

  it("shows fields with display 'extra' when showExtra is true", async () => {
    // GIVEN
    const schema = generateNodeSchema({
      attributes: [
        generateAttributeSchema({
          name: "name",
          label: "Name",
          display: "default",
          order_weight: 1000,
        }),
        generateAttributeSchema({
          name: "description",
          label: "Description",
          display: "extra",
          order_weight: 2000,
        }),
      ],
      relationships: [],
    });

    const objectData: NodeObjectWithMetadata = {
      id: "test-1",
      display_label: "Test",
      __typename: "BuiltinTag",
      name: generateNodeAttributeWithMetadata({ value: "test" }),
      description: generateNodeAttributeWithMetadata({ value: "a desc" }),
    };

    // WHEN
    const component = await render(
      <ObjectDataDisplay objectSchema={schema} objectData={objectData} showExtra />
    );

    // THEN
    await expect.element(component.getByText("Name")).toBeVisible();
    await expect.element(component.getByText("Description")).toBeVisible();
  });

  it("shows all default fields regardless of showExtra", async () => {
    // GIVEN
    const schema = generateNodeSchema({
      attributes: [
        generateAttributeSchema({
          name: "name",
          label: "Name",
          display: "default",
          order_weight: 1000,
        }),
        generateAttributeSchema({
          name: "description",
          label: "Description",
          display: "default",
          order_weight: 2000,
        }),
      ],
      relationships: [],
    });

    const objectData: NodeObjectWithMetadata = {
      id: "test-1",
      display_label: "Test",
      __typename: "BuiltinTag",
      name: generateNodeAttributeWithMetadata({ value: "test" }),
      description: generateNodeAttributeWithMetadata({ value: "a desc" }),
    };

    // WHEN
    const component = await render(
      <ObjectDataDisplay objectSchema={schema} objectData={objectData} />
    );

    // THEN
    await expect.element(component.getByText("Name")).toBeVisible();
    await expect.element(component.getByText("Description")).toBeVisible();
  });

  it("renders nothing when all fields are extra and showExtra is false", async () => {
    // GIVEN
    const schema = generateNodeSchema({
      attributes: [
        generateAttributeSchema({
          name: "name",
          label: "Name",
          display: "extra",
          order_weight: 1000,
        }),
      ],
      relationships: [],
    });

    const objectData: NodeObjectWithMetadata = {
      id: "test-1",
      display_label: "Test",
      __typename: "BuiltinTag",
      name: generateNodeAttributeWithMetadata({ value: "test" }),
    };

    // WHEN
    const component = await render(
      <ObjectDataDisplay objectSchema={schema} objectData={objectData} />
    );

    // THEN
    await expect.element(component.baseElement).not.toMatchTextContent("Name");
  });

  it("renders nothing when schema has no attributes or relationships", async () => {
    // GIVEN
    const schema = generateNodeSchema({
      attributes: [],
      relationships: [],
    });

    const objectData: NodeObjectWithMetadata = {
      id: "test-1",
      display_label: "Test",
      __typename: "BuiltinTag",
    };

    // WHEN
    const component = await render(
      <ObjectDataDisplay objectSchema={schema} objectData={objectData} />
    );

    // THEN
    await expect.element(component.baseElement).not.toMatchTextContent("Name");
  });

  it("hides extra relationships by default", async () => {
    // GIVEN
    const schema = generateNodeSchema({
      attributes: [
        generateAttributeSchema({
          name: "name",
          label: "Name",
          display: "default",
          order_weight: 1000,
        }),
      ],
      relationships: [
        generateRelationshipSchema({
          name: "device",
          label: "Device",
          peer: "InfraDevice",
          kind: "Parent",
          cardinality: "one",
          display: "extra",
          order_weight: 2000,
        }),
      ],
    });

    const objectData: NodeObjectWithMetadata = {
      id: "test-1",
      display_label: "Test",
      __typename: "BuiltinTag",
      name: generateNodeAttributeWithMetadata({ value: "test" }),
      device: generateRelationshipNodeWithMetadata({
        node: { id: "dev-1", display_label: "Device 1", __typename: "InfraDevice" },
      }),
    };

    // WHEN
    const component = await render(
      <ObjectDataDisplay objectSchema={schema} objectData={objectData} />
    );

    // THEN
    await expect.element(component.getByText("Name")).toBeVisible();
    await expect.element(component.baseElement).not.toMatchTextContent("Device");
  });

  it("shows extra relationships when showExtra is true", async () => {
    // GIVEN
    const schema = generateNodeSchema({
      attributes: [
        generateAttributeSchema({
          name: "name",
          label: "Name",
          display: "default",
          order_weight: 1000,
        }),
      ],
      relationships: [
        generateRelationshipSchema({
          name: "device",
          label: "Device",
          peer: "InfraDevice",
          kind: "Parent",
          cardinality: "one",
          display: "extra",
          order_weight: 2000,
        }),
      ],
    });

    const objectData: NodeObjectWithMetadata = {
      id: "test-1",
      display_label: "Test",
      __typename: "BuiltinTag",
      name: generateNodeAttributeWithMetadata({ value: "test" }),
      device: generateRelationshipNodeWithMetadata({
        node: { id: "dev-1", display_label: "Device 1", __typename: "InfraDevice" },
      }),
    };

    // WHEN
    const component = await render(
      <ObjectDataDisplay objectSchema={schema} objectData={objectData} showExtra />
    );

    // THEN
    await expect.element(component.getByText("Name")).toBeVisible();
    await expect.element(component.getByText("Device")).toBeVisible();
  });

  it("filters only extra fields in a mix of default and extra", async () => {
    // GIVEN
    const schema = generateNodeSchema({
      attributes: [
        generateAttributeSchema({
          name: "name",
          label: "Name",
          display: "default",
          order_weight: 1000,
        }),
        generateAttributeSchema({
          name: "description",
          label: "Description",
          display: "extra",
          order_weight: 2000,
        }),
        generateAttributeSchema({
          name: "status",
          label: "Status",
          display: "default",
          order_weight: 3000,
        }),
      ],
      relationships: [],
    });

    const objectData: NodeObjectWithMetadata = {
      id: "test-1",
      display_label: "Test",
      __typename: "BuiltinTag",
      name: generateNodeAttributeWithMetadata({ value: "test" }),
      description: generateNodeAttributeWithMetadata({ value: "a desc" }),
      status: generateNodeAttributeWithMetadata({ value: "active" }),
    };

    // WHEN
    const component = await render(
      <ObjectDataDisplay objectSchema={schema} objectData={objectData} />
    );

    // THEN
    await expect.element(component.getByText("Name")).toBeVisible();
    await expect.element(component.getByText("Status")).toBeVisible();
    await expect.element(component.baseElement).not.toMatchTextContent("Description");
  });

  it("shows eye icon on extra attribute rows when showExtra is true", async () => {
    // GIVEN
    const schema = generateNodeSchema({
      attributes: [
        generateAttributeSchema({
          name: "name",
          label: "Name",
          display: "default",
          order_weight: 1000,
        }),
        generateAttributeSchema({
          name: "description",
          label: "Description",
          display: "extra",
          order_weight: 2000,
        }),
      ],
      relationships: [],
    });

    const objectData: NodeObjectWithMetadata = {
      id: "test-1",
      display_label: "Test",
      __typename: "BuiltinTag",
      name: generateNodeAttributeWithMetadata({ value: "test" }),
      description: generateNodeAttributeWithMetadata({ value: "a desc" }),
    };

    // WHEN
    const component = await render(
      <ObjectDataDisplay objectSchema={schema} objectData={objectData} showExtra />
    );

    // THEN
    await expect.element(component.getByTestId("extra-field-indicator")).toBeVisible();
  });

  it("shows eye icon on extra relationship rows when showExtra is true", async () => {
    // GIVEN
    const schema = generateNodeSchema({
      attributes: [
        generateAttributeSchema({
          name: "name",
          label: "Name",
          display: "default",
          order_weight: 1000,
        }),
      ],
      relationships: [
        generateRelationshipSchema({
          name: "device",
          label: "Device",
          peer: "InfraDevice",
          kind: "Parent",
          cardinality: "one",
          display: "extra",
          order_weight: 2000,
        }),
      ],
    });

    const objectData: NodeObjectWithMetadata = {
      id: "test-1",
      display_label: "Test",
      __typename: "BuiltinTag",
      name: generateNodeAttributeWithMetadata({ value: "test" }),
      device: generateRelationshipNodeWithMetadata({
        node: { id: "dev-1", display_label: "Device 1", __typename: "InfraDevice" },
      }),
    };

    // WHEN
    const component = await render(
      <ObjectDataDisplay objectSchema={schema} objectData={objectData} showExtra />
    );

    // THEN
    await expect.element(component.getByTestId("extra-field-indicator")).toBeVisible();
  });

  it("does not show eye icon on default-only fields when showExtra is true", async () => {
    // GIVEN
    const schema = generateNodeSchema({
      attributes: [
        generateAttributeSchema({
          name: "name",
          label: "Name",
          display: "default",
          order_weight: 1000,
        }),
      ],
      relationships: [],
    });

    const objectData: NodeObjectWithMetadata = {
      id: "test-1",
      display_label: "Test",
      __typename: "BuiltinTag",
      name: generateNodeAttributeWithMetadata({ value: "test" }),
    };

    // WHEN
    const component = await render(
      <ObjectDataDisplay objectSchema={schema} objectData={objectData} showExtra />
    );

    // THEN
    expect(component.getByTestId("extra-field-indicator").query()).toBeNull();
  });

  it("does not show eye icon when showExtra is false", async () => {
    // GIVEN
    const schema = generateNodeSchema({
      attributes: [
        generateAttributeSchema({
          name: "name",
          label: "Name",
          display: "default",
          order_weight: 1000,
        }),
        generateAttributeSchema({
          name: "description",
          label: "Description",
          display: "extra",
          order_weight: 2000,
        }),
      ],
      relationships: [],
    });

    const objectData: NodeObjectWithMetadata = {
      id: "test-1",
      display_label: "Test",
      __typename: "BuiltinTag",
      name: generateNodeAttributeWithMetadata({ value: "test" }),
      description: generateNodeAttributeWithMetadata({ value: "a desc" }),
    };

    // WHEN
    const component = await render(
      <ObjectDataDisplay objectSchema={schema} objectData={objectData} />
    );

    // THEN
    expect(component.getByTestId("extra-field-indicator").query()).toBeNull();
  });

  it("excludes relationships listed in excludeRelationships", async () => {
    // GIVEN
    const schema = generateNodeSchema({
      attributes: [
        generateAttributeSchema({
          name: "name",
          label: "Name",
          display: "default",
          order_weight: 1000,
        }),
      ],
      relationships: [
        generateRelationshipSchema({
          name: "device",
          label: "Device",
          peer: "InfraDevice",
          kind: "Parent",
          cardinality: "one",
          display: "default",
          order_weight: 2000,
        }),
        generateRelationshipSchema({
          name: "children",
          label: "Children",
          peer: "BuiltinIPPrefix",
          kind: "Attribute",
          cardinality: "many",
          display: "default",
          order_weight: 3000,
        }),
      ],
    });

    const objectData: NodeObjectWithMetadata = {
      id: "test-1",
      display_label: "Test",
      __typename: "BuiltinTag",
      name: generateNodeAttributeWithMetadata({ value: "test" }),
      device: generateRelationshipNodeWithMetadata({
        node: { id: "dev-1", display_label: "Device 1", __typename: "InfraDevice" },
      }),
      children: {
        edges: [
          {
            node: { id: "child-1", display_label: "Child 1", __typename: "BuiltinIPPrefix" },
            properties: {
              updated_at: "2024-01-01",
              source: null,
              owner: null,
            },
          },
        ],
        ...generateFieldMetadata(),
      },
    };

    // WHEN
    const component = await render(
      <ObjectDataDisplay
        objectSchema={schema}
        objectData={objectData}
        excludeRelationships={["children"]}
      />
    );

    // THEN
    await expect.element(component.getByText("Name")).toBeVisible();
    await expect.element(component.getByText("Device")).toBeVisible();
    await expect.element(component.baseElement).not.toMatchTextContent("Children");
  });

  it("skips fields that have no corresponding data in objectData", async () => {
    // GIVEN
    const schema = generateNodeSchema({
      attributes: [
        generateAttributeSchema({
          name: "name",
          label: "Name",
          display: "default",
          order_weight: 1000,
        }),
        generateAttributeSchema({
          name: "missing_field",
          label: "Missing",
          display: "default",
          order_weight: 2000,
        }),
      ],
      relationships: [],
    });

    const objectData: NodeObjectWithMetadata = {
      id: "test-1",
      display_label: "Test",
      __typename: "BuiltinTag",
      name: generateNodeAttributeWithMetadata({ value: "test" }),
    };

    // WHEN
    const component = await render(
      <ObjectDataDisplay objectSchema={schema} objectData={objectData} />
    );

    // THEN
    await expect.element(component.getByText("Name")).toBeVisible();
    await expect.element(component.baseElement).not.toMatchTextContent("Missing");
  });
});

describe("ObjectDataDisplay - field details", () => {
  const schema = generateNodeSchema({
    attributes: [
      generateAttributeSchema({ name: "description", label: "Description", order_weight: 1000 }),
      generateAttributeSchema({ name: "vlan_id", label: "VLAN ID", order_weight: 2000 }),
    ],
    relationships: [
      generateRelationshipSchema({
        name: "site",
        label: "Site",
        cardinality: "one",
        order_weight: 3000,
      }),
      generateRelationshipSchema({
        name: "tags",
        label: "Tags",
        cardinality: "many",
        order_weight: 4000,
      }),
      generateRelationshipSchema({
        name: "vlan_id_from_resource_pool",
        label: "VLAN ID pool",
        cardinality: "one",
        kind: "Hidden",
        order_weight: 5000,
      }),
    ],
  });

  const objectData: NodeObjectWithMetadata = {
    id: "test-1",
    display_label: "Test",
    __typename: "BuiltinTag",
    description: generateNodeAttributeWithMetadata({ value: "a desc" }),
    vlan_id: generateNodeAttributeWithMetadata({ value: 120 }),
    site: generateRelationshipNodeWithMetadata({
      node: { id: "site-1", display_label: "atl1", __typename: "LocationSite" },
    }),
    tags: {
      edges: [
        {
          node: { id: "tag-1", display_label: "blue", __typename: "BuiltinTag" },
          properties: { updated_at: null, source: null, owner: null },
        },
      ],
      ...generateFieldMetadata(),
    },
    vlan_id_from_resource_pool: generateRelationshipNodeWithMetadata({
      node: { id: "pool-1", display_label: "VLAN pool", __typename: "CoreNumberPool" },
    }),
  };

  const initialNodeSchemas = store.get(nodeSchemasAtom);

  beforeAll(() => {
    store.set(nodeSchemasAtom, [
      generateNodeSchema({ kind: "LocationSite", name: "Site", namespace: "Location" }),
      generateNodeSchema({ kind: "BuiltinTag", name: "Tag", namespace: "Builtin" }),
      generateNodeSchema({ kind: "CoreNumberPool", name: "NumberPool", namespace: "Core" }),
    ]);
  });

  afterAll(() => store.set(nodeSchemasAtom, initialNodeSchemas));

  it("shows the details of each field in the row of that field", async () => {
    // GIVEN
    const renderFieldDetails = vi.fn((fieldSchema: { name: string }) => (
      <p>Details of {fieldSchema.name}</p>
    ));

    // WHEN
    const component = await render(
      <ObjectDataDisplay
        objectSchema={schema}
        objectData={objectData}
        renderFieldDetails={renderFieldDetails}
      />
    );

    // THEN
    const valueCell = (value: string) =>
      component.getByRole("definition").filter({ hasText: value });
    await expect
      .element(valueCell("a desc").getByText("Details of description", { exact: true }))
      .toBeVisible();
    await expect
      .element(valueCell("atl1").getByText("Details of site", { exact: true }))
      .toBeVisible();
    await expect
      .element(valueCell("blue").getByText("Details of tags", { exact: true }))
      .toBeVisible();
  });

  it("shows the details of an attribute whose value comes from a resource pool", async () => {
    // GIVEN
    const renderFieldDetails = vi.fn((fieldSchema: { name: string }) => (
      <p>Details of {fieldSchema.name}</p>
    ));

    // WHEN
    const component = await render(
      <ObjectDataDisplay
        objectSchema={schema}
        objectData={objectData}
        renderFieldDetails={renderFieldDetails}
      />
    );

    // THEN
    await expect
      .element(
        component
          .getByRole("definition")
          .filter({ hasText: "VLAN pool" })
          .getByText("Details of vlan_id", { exact: true })
      )
      .toBeVisible();
  });

  it("shows no details when none is asked for", async () => {
    // GIVEN
    const fieldsWithoutDetails = { objectSchema: schema, objectData };

    // WHEN
    const component = await render(<ObjectDataDisplay {...fieldsWithoutDetails} />);

    // THEN
    await expect.element(component.getByText("a desc")).toBeVisible();
    await expect.element(component.getByText(/^Details of/)).not.toBeInTheDocument();
  });
});

describe("ObjectDataDisplay - metadata edition", () => {
  const schema = generateNodeSchema({
    kind: "TestDevice",
    attributes: [
      generateAttributeSchema({ name: "name", label: "Name", order_weight: 1000 }),
      generateAttributeSchema({ name: "role", label: "Role", order_weight: 2000 }),
      generateAttributeSchema({
        name: "computed",
        label: "Computed",
        read_only: true,
        order_weight: 3000,
      }),
    ],
    relationships: [
      generateRelationshipSchema({
        name: "site",
        label: "Site",
        peer: "TestSite",
        kind: "Attribute",
        cardinality: "one",
        order_weight: 4000,
      }),
      generateRelationshipSchema({
        name: "prefix",
        label: "Prefix",
        peer: "TestSite",
        kind: "Attribute",
        cardinality: "one",
        read_only: true,
        order_weight: 5000,
      }),
      generateRelationshipSchema({
        name: "neighbors",
        label: "Neighbors",
        peer: "TestSite",
        kind: "Attribute",
        cardinality: "many",
        order_weight: 6000,
      }),
    ],
  });

  const CAN_EDIT = { edit: "ALLOW" } as const;

  const objectData: NodeObjectWithMetadata = {
    id: "device-1",
    display_label: "atl1-core1",
    __typename: "TestDevice",
    name: generateNodeAttributeWithMetadata({ value: "atl1-core1" }),
    role: generateNodeAttributeWithMetadata({ value: "core", permissions: CAN_EDIT }),
    computed: generateNodeAttributeWithMetadata({ value: "atl1-core1 core" }),
    site: generateRelationshipNodeWithMetadata({
      node: { id: "site-1", display_label: "atl1", __typename: "TestSite" },
      permissions: CAN_EDIT,
    }),
    prefix: generateRelationshipNodeWithMetadata({
      node: { id: "prefix-1", display_label: "10.0.0.0/8", __typename: "TestSite" },
    }),
    neighbors: {
      edges: [
        generateRelationshipNodeWithMetadata({
          node: { id: "site-2", display_label: "ord1", __typename: "TestSite" },
        }),
      ],
      ...generateFieldMetadata({ permissions: CAN_EDIT }),
    },
  };

  beforeEach(() => {
    store.set(nodeSchemasAtom, [schema, generateNodeSchema({ kind: "TestSite" })]);
    vi.mocked(updateObject)
      .mockReset()
      .mockResolvedValue({ id: "device-1", display_label: "atl1-core1", __typename: "TestDevice" });
    vi.mocked(getObjectsCount).mockResolvedValue(0);
    vi.mocked(getRelationships).mockResolvedValue([]);
  });

  const openFieldMetadata = async (value: string) => {
    const component = await render(
      <ObjectDataDisplay objectSchema={schema} objectData={objectData} />
    );
    await component
      .getByRole("definition")
      .filter({ has: page.getByText(value, { exact: true }) })
      .getByRole("button", { name: "View metadata" })
      .click();
    return component;
  };

  const editAndPickNoOwner = async (component: Awaited<ReturnType<typeof openFieldMetadata>>) => {
    await component.getByRole("button", { name: "Edit metadata" }).click();
    await component.getByRole("button", { name: /Owners/ }).click();
    await component.getByRole("option", { name: "No owner" }).click();
    await userEvent.keyboard("{Escape}");
  };

  it.each([
    { field: "attribute", value: "core", fieldName: "role" },
    { field: "one-peer relationship", value: "atl1", fieldName: "site" },
    { field: "many-peer relationship", value: "ord1", fieldName: "neighbors" },
  ])("saves the owners of the $field whose popover is open", async ({ value, fieldName }) => {
    // GIVEN
    const component = await openFieldMetadata(value);
    await editAndPickNoOwner(component);

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect
      .poll(() => vi.mocked(updateObject).mock.calls[0]?.[0])
      .toMatchObject({
        objectKind: "TestDevice",
        data: { id: "device-1", [fieldName]: { owners: [] } },
      });
  });

  it.each([
    ["ALLOW", /permission to change data on the default branch/],
    ["DENY", /permission to edit Role/],
  ] as const)("explains the default branch lock for field decision %s", async (edit, reason) => {
    vi.mocked(hasGlobalPermission).mockResolvedValue(false);
    const component = await render(
      <CurrentBranchProvider
        value={{ currentBranch: generateBranch({ is_default: true }), setCurrentBranch: () => {} }}
      >
        <ObjectDataDisplay
          objectSchema={schema}
          objectData={{
            ...objectData,
            role: generateNodeAttributeWithMetadata({ value: "core", permissions: { edit } }),
          }}
        />
      </CurrentBranchProvider>
    );
    const row = component
      .getByRole("definition")
      .filter({ has: page.getByText("core", { exact: true }) });
    await row.getByRole("button", { name: /Why can't I edit/ }).click();
    await expect.element(component.getByText(reason)).toBeVisible();
    await userEvent.keyboard("{Escape}");
    await row.getByRole("button", { name: "View metadata" }).click();
    await expect
      .element(component.getByRole("button", { name: "Edit metadata" }))
      .toHaveAttribute("aria-disabled", "true");
    expect(hasGlobalPermission).toHaveBeenCalledTimes(1);
  });

  it("saves metadata on the pool supplying a template relationship", async ({ onTestFinished }) => {
    const template = generateTemplateSchema({
      kind: "TemplateTestDevice",
      name: "TestDevice",
      attributes: [],
      relationships: ["primary_address", "primary_address_from_resource_pool"].map((name) =>
        generateRelationshipSchema({
          name,
          kind: "Attribute",
          cardinality: "one",
          read_only: false,
        })
      ),
    });
    const previous = store.get(templateSchemasAtom);
    store.set(templateSchemasAtom, [template]);
    onTestFinished(() => {
      store.set(templateSchemasAtom, previous);
    });
    const data: NodeObjectWithMetadata = {
      id: "obj",
      __typename: "TemplateTestDevice",
      display_label: "Test",
      primary_address: generateRelationshipNodeWithMetadata({
        node: null,
        permissions: { edit: "DENY" },
      }),
      primary_address_from_resource_pool: generateRelationshipNodeWithMetadata({
        node: { id: "pool", __typename: "CoreIPAddressPool", display_label: "Pool" },
        permissions: CAN_EDIT,
        ownership: { status: "not-set" },
      }),
    };
    const component = await render(<ObjectDataDisplay objectSchema={template} objectData={data} />);
    await component.getByRole("button", { name: "View metadata" }).click();
    await editAndPickNoOwner(component);
    await component.getByRole("button", { name: "Save" }).click();
    await expect
      .poll(() => vi.mocked(updateObject).mock.calls[0]?.[0].data)
      .toEqual({ id: "obj", primary_address_from_resource_pool: { owners: [] } });
  });

  it("edits the metadata inside the popover, without a side panel", async () => {
    // GIVEN
    const component = await openFieldMetadata("core");

    // WHEN
    await component.getByRole("button", { name: "Edit metadata" }).click();

    // THEN
    const popover = component.getByTestId("metadata-tooltip");
    await expect.element(popover.getByRole("button", { name: "Save" })).toBeVisible();
    await expect.element(popover.getByText("Role", { exact: true })).toBeVisible();
    expect(component.getByRole("dialog", { name: "sheet" }).query()).toBeNull();
  });

  it("shows the metadata again once it is saved", async () => {
    // GIVEN
    const component = await openFieldMetadata("core");
    await editAndPickNoOwner(component);

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect.element(component.getByText("Metadata updated")).toBeVisible();
    await expect.element(component.getByRole("button", { name: "Edit metadata" })).toBeVisible();
    expect(component.getByRole("button", { name: "Save" }).query()).toBeNull();
  });

  it("keeps the popover open when Escape leaves the form", async () => {
    // GIVEN
    const component = await openFieldMetadata("core");
    await component.getByRole("button", { name: "Edit metadata" }).click();

    // WHEN
    await userEvent.keyboard("{Escape}");

    // THEN
    await expect.element(component.getByRole("button", { name: "Edit metadata" })).toBeVisible();
    await expect.element(component.getByTestId("metadata-tooltip")).toBeVisible();
  });

  it("closes on a click outside, dropping the changes", async () => {
    // GIVEN
    const component = await openFieldMetadata("core");
    await editAndPickNoOwner(component);

    // WHEN
    await userEvent.click(document.body, { position: { x: 5, y: 5 } });

    // THEN
    await expect.element(component.getByTestId("metadata-tooltip")).not.toBeInTheDocument();
    expect(vi.mocked(updateObject)).not.toHaveBeenCalled();
  });

  it.each([
    { field: "attribute", value: "atl1-core1 core" },
    { field: "relationship", value: "10.0.0.0/8" },
  ])("does not offer to edit the metadata of a read-only $field", async ({ value }) => {
    // WHEN
    const component = await openFieldMetadata(value);

    // THEN
    await expect.element(component.getByTestId("metadata-tooltip")).toBeVisible();
    expect(component.getByRole("button", { name: "Edit metadata" }).query()).toBeNull();
  });
});
