import { beforeEach, describe, expect, it, vi } from "vitest";
import { page } from "vitest/browser";

import { store } from "@/shared/stores";

import type { NodeObjectWithMetadata } from "@/entities/nodes/object/domain/model/node";
import { useUpdateObjectMutation } from "@/entities/nodes/object/ui/queries/update-object.mutation";
import { nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { render } from "../../../../../../../tests/components/render";
import {
  generateNodeAttributeWithMetadata,
  generateRelationshipNodeWithMetadata,
} from "../../../../../../../tests/fake/node";
import { generatePermission } from "../../../../../../../tests/fake/permission";
import {
  generateAttributeSchema,
  generateNodeSchema,
  generateRelationshipSchema,
} from "../../../../../../../tests/fake/schema";
import { ObjectDataDisplay } from "./object-data-display";

vi.mock("@/entities/nodes/object/ui/queries/update-object.mutation", () => ({
  useUpdateObjectMutation: vi.fn(),
}));

const permission = generatePermission();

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
      <ObjectDataDisplay objectSchema={schema} objectData={objectData} permission={permission} />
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
      <ObjectDataDisplay
        objectSchema={schema}
        objectData={objectData}
        permission={permission}
        showExtra
      />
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
      <ObjectDataDisplay objectSchema={schema} objectData={objectData} permission={permission} />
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
      <ObjectDataDisplay objectSchema={schema} objectData={objectData} permission={permission} />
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
      <ObjectDataDisplay objectSchema={schema} objectData={objectData} permission={permission} />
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
      <ObjectDataDisplay objectSchema={schema} objectData={objectData} permission={permission} />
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
      <ObjectDataDisplay
        objectSchema={schema}
        objectData={objectData}
        permission={permission}
        showExtra
      />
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
      <ObjectDataDisplay objectSchema={schema} objectData={objectData} permission={permission} />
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
      <ObjectDataDisplay
        objectSchema={schema}
        objectData={objectData}
        permission={permission}
        showExtra
      />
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
      <ObjectDataDisplay
        objectSchema={schema}
        objectData={objectData}
        permission={permission}
        showExtra
      />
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
      <ObjectDataDisplay
        objectSchema={schema}
        objectData={objectData}
        permission={permission}
        showExtra
      />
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
      <ObjectDataDisplay objectSchema={schema} objectData={objectData} permission={permission} />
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
              is_protected: false,
              source: null,
              owner: null,
            },
          },
        ],
        properties: {
          updated_at: "2024-01-01",
          is_protected: false,
          source: null,
          owner: null,
        },
      },
    };

    // WHEN
    const component = await render(
      <ObjectDataDisplay
        objectSchema={schema}
        objectData={objectData}
        permission={permission}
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
      <ObjectDataDisplay objectSchema={schema} objectData={objectData} permission={permission} />
    );

    // THEN
    await expect.element(component.getByText("Name")).toBeVisible();
    await expect.element(component.baseElement).not.toMatchTextContent("Missing");
  });
});

describe("ObjectDataDisplay - metadata edition", () => {
  const updateObject = vi.fn();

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
    ],
  });

  const objectData: NodeObjectWithMetadata = {
    id: "device-1",
    display_label: "atl1-core1",
    __typename: "TestDevice",
    name: generateNodeAttributeWithMetadata({ value: "atl1-core1" }),
    role: generateNodeAttributeWithMetadata({ value: "core" }),
    computed: generateNodeAttributeWithMetadata({ value: "atl1-core1 core" }),
    site: generateRelationshipNodeWithMetadata({
      node: { id: "site-1", display_label: "atl1", __typename: "TestSite" },
    }),
    prefix: generateRelationshipNodeWithMetadata({
      node: { id: "prefix-1", display_label: "10.0.0.0/8", __typename: "TestSite" },
    }),
  };

  beforeEach(() => {
    store.set(nodeSchemasAtom, [generateNodeSchema({ kind: "TestSite" })]);
    updateObject.mockReset().mockResolvedValue({});
    vi.mocked(useUpdateObjectMutation, { partial: true }).mockReturnValue({
      mutateAsync: updateObject,
    });
  });

  const openFieldMetadata = async (value: string) => {
    const component = await render(
      <ObjectDataDisplay objectSchema={schema} objectData={objectData} permission={permission} />
    );
    await component
      .getByRole("definition")
      .filter({ has: page.getByText(value, { exact: true }) })
      .getByRole("button", { name: "View metadata" })
      .click();
    return component;
  };

  const protectField = async (component: Awaited<ReturnType<typeof openFieldMetadata>>) => {
    await component.getByRole("button", { name: "Edit metadata" }).click();
    const sheet = component.getByRole("dialog", { name: "sheet" });
    await sheet.getByText("True", { exact: true }).click();
    await sheet.getByRole("button", { name: "Save" }).click();
  };

  it("edits the metadata of the attribute whose popover is open", async () => {
    // GIVEN
    const component = await openFieldMetadata("core");

    // WHEN
    await protectField(component);

    // THEN
    await expect
      .poll(() => updateObject.mock.calls)
      .toEqual([
        [
          {
            objectKind: "TestDevice",
            data: { id: "device-1", role: { is_protected: true, owner: null, source: null } },
          },
        ],
      ]);
  });

  it("edits the metadata of a relationship without changing its peer", async () => {
    // GIVEN
    const component = await openFieldMetadata("atl1");

    // WHEN
    await protectField(component);

    // THEN
    await expect
      .poll(() => updateObject.mock.calls)
      .toEqual([
        [
          {
            objectKind: "TestDevice",
            data: {
              id: "device-1",
              site: {
                id: "site-1",
                _relation__is_protected: true,
                _relation__owner: null,
                _relation__source: null,
              },
            },
          },
        ],
      ]);
  });

  it("names the field in the edit panel", async () => {
    // GIVEN
    const component = await openFieldMetadata("core");

    // WHEN
    await component.getByRole("button", { name: "Edit metadata" }).click();

    // THEN
    const sheet = component.getByRole("dialog", { name: "sheet" });
    await expect.element(sheet.getByText("Role", { exact: true })).toBeVisible();
  });

  it("closes the edit panel once the metadata is saved", async () => {
    // GIVEN
    const component = await openFieldMetadata("core");

    // WHEN
    await protectField(component);

    // THEN
    await expect.element(component.getByText("Metadata updated")).toBeVisible();
    await expect.element(component.getByRole("dialog", { name: "sheet" })).not.toBeInTheDocument();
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
