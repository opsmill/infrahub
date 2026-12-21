import { describe, expect, test } from "vitest";

import { render } from "../../../../tests/components/render";
import {
  generateAttributeSchema,
  generateDetailsSectionSchema,
  generateNodeSchema,
  generateRelationshipSchema,
  generateSectionSchema,
} from "../../../../tests/fake/schema";
import { SchemaViewer } from "./schema-viewer";

describe("SchemaViewer Component", () => {
  test("displays node description", async () => {
    // GIVEN
    const schema = generateNodeSchema({
      name: "Node",
      namespace: "Test",
      description: "Test Node description",
    });

    const component = await render(<SchemaViewer schema={schema} onClose={() => {}} />);

    // THEN
    await expect
      .element(component.getByRole("paragraph").getByText("Test Node description"))
      .toBeVisible();
  });

  test("displays text attribute details", async () => {
    // GIVEN
    const schema = generateNodeSchema({
      name: "Node",
      namespace: "Test",
      attributes: [
        generateAttributeSchema({
          id: "random-id",
          name: "attribute",
          label: "attribute",
          kind: "Text",
          optional: false,
          read_only: false,
          computed_attribute: {
            kind: "Jinja2",
            jinja2_template: "test",
          },
          parameters: {
            regex: "test-regex",
            state: "present",
            min_length: 1,
            max_length: 10,
          },
        }),
      ],
    });

    const component = await render(<SchemaViewer schema={schema} onClose={() => {}} />);

    // WHEN
    await component.getByText("Attributes").click();
    await component.getByText("attribute Text").click();

    // THEN
    await expect.element(component.getByText("random-id")).toBeVisible();
    await expect.element(component.getByText("CoreTransformJinja2")).toBeVisible();
    await expect.element(component.getByText("test-regex")).toBeVisible();
    await expect.element(component.getByText("Min length1")).toBeVisible();
    await expect.element(component.getByText("Max length10")).toBeVisible();
  });

  test("displays attribute display value", async () => {
    // GIVEN
    const schema = generateNodeSchema({
      name: "Node",
      namespace: "Test",
      attributes: [
        generateAttributeSchema({
          name: "attribute",
          label: "Attribute",
          display: "extra",
        }),
      ],
    });

    const component = await render(<SchemaViewer schema={schema} onClose={() => {}} />);

    // WHEN
    await component.getByText("Attributes").click();
    await component.getByText("Attribute Text").click();

    // THEN
    await expect.element(component.getByText("Display", { exact: true })).toBeVisible();
    await expect.element(component.getByText("extra", { exact: true }).first()).toBeVisible();
  });

  test("displays number pool attribute details", async () => {
    // GIVEN
    const schema = generateNodeSchema({
      name: "Node",
      namespace: "Test",
      attributes: [
        generateAttributeSchema({
          id: "random-id",
          name: "attribute",
          label: "Attribute",
          kind: "NumberPool",
          optional: false,
          read_only: false,
          parameters: {
            state: "present",
            number_pool_id: "random-pool-id",
            start_range: 10,
            end_range: 100,
          },
        }),
      ],
    });

    const component = await render(<SchemaViewer schema={schema} onClose={() => {}} />);

    // WHEN
    await component.getByText("Attributes").click();
    await component.getByText("Attribute NumberPool").click();

    // THEN
    await expect.element(component.getByText("random-pool-id")).toBeVisible();
    await expect.element(component.getByText("Number pool")).toBeVisible();
    await expect.element(component.getByText("10 – 100", { exact: true })).toBeVisible();
    await expect.element(component.getByText("Start range (deprecated)10")).toBeVisible();
    await expect.element(component.getByText("End range (deprecated)100")).toBeVisible();
  });

  test("lists every range and the allocation scope of a number pool attribute", async () => {
    // GIVEN
    const schema = generateNodeSchema({
      name: "Node",
      namespace: "Test",
      attributes: [
        generateAttributeSchema({
          name: "attribute",
          label: "Attribute",
          kind: "NumberPool",
          parameters: {
            number_pool_id: "random-pool-id",
            ranges: [
              { start: 200, end: null, weight: 5 },
              { start: null, end: 99, weight: null },
            ],
            allocation_scope: ["device", "encapsulation"],
          },
        }),
      ],
    });

    const component = await render(<SchemaViewer schema={schema} onClose={() => {}} />);

    // WHEN
    await component.getByText("Attributes").click();
    await component.getByText("Attribute NumberPool").click();

    // THEN
    await expect.element(component.getByText("MIN – 99", { exact: true })).toBeVisible();
    await expect
      .element(component.getByText("200 – MAX (weight 5)", { exact: true }))
      .toBeVisible();
    await expect.element(component.getByText("device", { exact: true })).toBeVisible();
    await expect.element(component.getByText("encapsulation", { exact: true })).toBeVisible();
    expect(component.getByText(/\(deprecated\)/).query()).toBeNull();
  });

  test("shows a number pool attribute without declared ranges as one open range", async () => {
    // GIVEN
    const schema = generateNodeSchema({
      name: "Node",
      namespace: "Test",
      attributes: [
        generateAttributeSchema({
          name: "attribute",
          label: "Attribute",
          kind: "NumberPool",
          parameters: { number_pool_id: "random-pool-id" },
        }),
      ],
    });

    const component = await render(<SchemaViewer schema={schema} onClose={() => {}} />);

    // WHEN
    await component.getByText("Attributes").click();
    await component.getByText("Attribute NumberPool").click();

    // THEN
    await expect.element(component.getByText("MIN – MAX", { exact: true })).toBeVisible();
  });

  test("shows a number pool attribute declaring an empty range list as having no range", async () => {
    // GIVEN
    const schema = generateNodeSchema({
      name: "Node",
      namespace: "Test",
      attributes: [
        generateAttributeSchema({
          name: "attribute",
          label: "Attribute",
          kind: "NumberPool",
          parameters: { number_pool_id: "random-pool-id", ranges: [] },
        }),
      ],
    });

    const component = await render(<SchemaViewer schema={schema} onClose={() => {}} />);

    // WHEN
    await component.getByText("Attributes").click();
    await component.getByText("Attribute NumberPool").click();

    // THEN
    await expect.element(component.getByText("No range", { exact: true })).toBeVisible();
  });

  test("displays number attribute details", async () => {
    // GIVEN
    const schema = generateNodeSchema({
      name: "Node",
      namespace: "Test",
      attributes: [
        generateAttributeSchema({
          id: "random-id",
          name: "attribute",
          label: "Attribute",
          kind: "Number",
          optional: false,
          read_only: false,
          parameters: {
            state: "present",
            min_value: -10,
            max_value: 100,
            excluded_values: "1,2,3",
          },
        }),
      ],
    });

    const component = await render(<SchemaViewer schema={schema} onClose={() => {}} />);

    // WHEN
    await component.getByText("Attributes").click();
    await component.getByText("Attribute Number").click();

    // THEN
    await expect.element(component.getByText("Min value-10")).toBeVisible();
    await expect.element(component.getByText("Max value100")).toBeVisible();
    await expect.element(component.getByText("Excluded values1,2,3")).toBeVisible();
  });

  test("displays Jinja2 template details", async () => {
    // GIVEN
    const schema = generateNodeSchema({
      name: "Node",
      namespace: "Test",
      attributes: [
        generateAttributeSchema({
          id: "random-id",
          name: "attribute",
          label: "attribute",
          kind: "Text",
          optional: false,
          read_only: false,
          computed_attribute: {
            kind: "Jinja2",
            jinja2_template: "{{ name__value | upper }}",
          },
        }),
      ],
    });

    const component = await render(<SchemaViewer schema={schema} onClose={() => {}} />);

    // WHEN
    await component.getByText("Attributes").click();
    await component.getByText("attribute Text").click();
    await component.getByTestId("jinja2-transform-button").click();

    // THEN
    await expect.element(component.getByText("Jinja2 Template")).toBeVisible();
    await expect.element(component.getByText("{{ name__value | upper }}").first()).toBeVisible();
  });

  test("displays Python transform details", async () => {
    // GIVEN
    const schema = generateNodeSchema({
      name: "Node",
      namespace: "Test",
      attributes: [
        generateAttributeSchema({
          id: "random-id",
          name: "attribute",
          label: "attribute",
          kind: "Text",
          optional: false,
          read_only: false,
          computed_attribute: {
            kind: "TransformPython",
            transform: "test-transform",
          },
        }),
      ],
    });

    const component = await render(<SchemaViewer schema={schema} onClose={() => {}} />);

    // WHEN
    await component.getByText("Attributes").click();
    await component.getByText("attribute Text").click();

    // THEN
    await expect.element(component.getByText("CoreTransformPython")).toBeVisible();
    await expect.element(component.getByText("test-transform").first()).toBeVisible();
  });

  test("displays relationship display value", async () => {
    // GIVEN
    const schema = generateNodeSchema({
      name: "Node",
      namespace: "Test",
      relationships: [
        generateRelationshipSchema({
          id: "relationship-id",
          name: "relationship",
          label: "Extra Relationship",
          display: "extra",
        }),
      ],
    });

    const component = await render(<SchemaViewer schema={schema} onClose={() => {}} />);

    // WHEN
    await component.getByText("Relationships").click();
    await component.getByText("Extra Relationship").click();

    // THEN
    await expect.element(component.getByText("Display", { exact: true })).toBeVisible();
    await expect.element(component.getByText("extra", { exact: true }).first()).toBeVisible();
  });

  test("lists every section of a node in the Sections tab, Details included, closed", async () => {
    // GIVEN
    const schema = generateNodeSchema({
      name: "Node",
      namespace: "Test",
      sections: [
        generateDetailsSectionSchema(),
        generateSectionSchema({
          name: "lacp",
          label: "LACP settings",
          description: "Link aggregation",
        }),
        generateSectionSchema({ name: "vlan", label: "VLAN settings" }),
      ],
    });
    const component = await render(<SchemaViewer schema={schema} onClose={() => {}} />);

    // WHEN
    await component.getByRole("tab", { name: "Sections" }).click();

    // THEN
    await expect.element(component.getByText("Details details")).toBeVisible();
    await expect.element(component.getByText("LACP settings lacp")).toBeVisible();
    await expect.element(component.getByText("Link aggregation", { exact: true })).toBeVisible();
    await expect.element(component.getByText("VLAN settings vlan")).toBeVisible();
    expect(component.getByText("Namelacp", { exact: true }).query()).toBeNull();
  });

  test("shows the properties of a section when it is opened", async () => {
    // GIVEN
    const schema = generateNodeSchema({
      name: "Node",
      namespace: "Test",
      sections: [
        generateDetailsSectionSchema(),
        generateSectionSchema({
          name: "lacp",
          label: "LACP settings",
          order_weight: 2000,
          collapsed: true,
          description: "Link aggregation",
          inherited: true,
        }),
      ],
    });
    const component = await render(
      <SchemaViewer schema={schema} onClose={() => {}} defaultTab="sections" />
    );

    // WHEN
    await component.getByText("LACP settings lacp").click();

    // THEN
    await expect.element(component.getByText("Namelacp", { exact: true })).toBeVisible();
    await expect.element(component.getByText("LabelLACP settings", { exact: true })).toBeVisible();
    await expect
      .element(component.getByText("DescriptionLink aggregation", { exact: true }))
      .toBeVisible();
    await expect.element(component.getByText("Order weight2000", { exact: true })).toBeVisible();
    await expect.element(component.getByText("Collapsibletrue", { exact: true })).toBeVisible();
    await expect.element(component.getByText("Collapsedtrue", { exact: true })).toBeVisible();
    await expect.element(component.getByText("Inheritedtrue", { exact: true })).toBeVisible();
    await expect.element(component.getByText("Builtinfalse", { exact: true })).toBeVisible();
  });

  test("shows the built-in Details section as built in and not collapsible", async () => {
    // GIVEN
    const schema = generateNodeSchema({
      name: "Node",
      namespace: "Test",
      sections: [generateDetailsSectionSchema()],
    });
    const component = await render(
      <SchemaViewer schema={schema} onClose={() => {}} defaultTab="sections" />
    );

    // WHEN
    await component.getByText("Details details").click();

    // THEN
    await expect.element(component.getByText("Order weight1", { exact: true })).toBeVisible();
    await expect.element(component.getByText("Collapsiblefalse", { exact: true })).toBeVisible();
    await expect.element(component.getByText("Builtintrue", { exact: true })).toBeVisible();
  });

  test("does not list the fields of a section in the Sections tab", async () => {
    // GIVEN
    const schema = generateNodeSchema({
      name: "Node",
      namespace: "Test",
      sections: [
        generateDetailsSectionSchema(),
        generateSectionSchema({ name: "lacp", label: "LACP settings" }),
      ],
      attributes: [
        generateAttributeSchema({ name: "lacp_rate", label: "LACP rate", section: "lacp" }),
      ],
    });
    const component = await render(
      <SchemaViewer schema={schema} onClose={() => {}} defaultTab="sections" />
    );

    // WHEN
    await component.getByText("LACP settings lacp").click();

    // THEN
    await expect.element(component.getByText("Namelacp", { exact: true })).toBeVisible();
    expect(component.getByText("LACP rate").query()).toBeNull();
  });

  test("shows No section for a node without sections", async () => {
    // GIVEN
    const schema = generateNodeSchema({ name: "Node", namespace: "Test", sections: [] });
    const component = await render(<SchemaViewer schema={schema} onClose={() => {}} />);

    // WHEN
    await component.getByRole("tab", { name: "Sections" }).click();

    // THEN
    await expect.element(component.getByText("No section", { exact: true })).toBeVisible();
  });

  test("does not list the sections in the Properties tab", async () => {
    // GIVEN
    const schema = generateNodeSchema({
      name: "Node",
      namespace: "Test",
      sections: [
        generateDetailsSectionSchema(),
        generateSectionSchema({ name: "lacp", label: "LACP settings" }),
      ],
    });

    // WHEN
    const component = await render(<SchemaViewer schema={schema} onClose={() => {}} />);

    // THEN
    await expect.element(component.getByText("Kind", { exact: true })).toBeVisible();
    expect(component.getByText("LACP settings").query()).toBeNull();
  });

  test("shows the section of an attribute", async () => {
    // GIVEN
    const schema = generateNodeSchema({
      name: "Node",
      namespace: "Test",
      attributes: [
        generateAttributeSchema({ name: "attribute", label: "Attribute", section: "lacp" }),
      ],
    });
    const component = await render(
      <SchemaViewer schema={schema} onClose={() => {}} defaultTab="attributes" />
    );

    // WHEN
    await component.getByText("Attribute Text").click();

    // THEN
    await expect.element(component.getByText("Sectionlacp", { exact: true })).toBeVisible();
  });

  test("shows the section of a relationship", async () => {
    // GIVEN
    const schema = generateNodeSchema({
      name: "Node",
      namespace: "Test",
      relationships: [
        generateRelationshipSchema({
          name: "relationship",
          label: "Grouped Relationship",
          section: "lacp",
        }),
      ],
    });
    const component = await render(
      <SchemaViewer schema={schema} onClose={() => {}} defaultTab="relationships" />
    );

    // WHEN
    await component.getByText("Grouped Relationship").click();

    // THEN
    await expect.element(component.getByText("Sectionlacp", { exact: true })).toBeVisible();
  });

  test("opens the section of an attribute in the Sections tab when its section is clicked", async () => {
    // GIVEN
    const schema = generateNodeSchema({
      name: "Node",
      namespace: "Test",
      sections: [
        generateDetailsSectionSchema(),
        generateSectionSchema({ name: "lacp", label: "LACP settings", order_weight: 2000 }),
      ],
      attributes: [
        generateAttributeSchema({ name: "attribute", label: "Attribute", section: "lacp" }),
      ],
    });
    const component = await render(
      <SchemaViewer schema={schema} onClose={() => {}} defaultTab="attributes" />
    );
    await component.getByText("Attribute Text").click();

    // WHEN
    await component.getByRole("button", { name: "lacp", exact: true }).click();

    // THEN
    await expect
      .element(component.getByRole("tab", { name: "Sections" }))
      .toHaveAttribute("aria-selected", "true");
    await expect.element(component.getByText("Order weight2000", { exact: true })).toBeVisible();
    expect(component.getByText("Order weight1", { exact: true }).query()).toBeNull();
  });

  test("opens the section of a relationship in the Sections tab when its section is clicked", async () => {
    // GIVEN
    const schema = generateNodeSchema({
      name: "Node",
      namespace: "Test",
      sections: [
        generateDetailsSectionSchema(),
        generateSectionSchema({ name: "lacp", label: "LACP settings", order_weight: 2000 }),
      ],
      relationships: [
        generateRelationshipSchema({
          name: "relationship",
          label: "Main Relationship",
          section: "details",
        }),
      ],
    });
    const component = await render(
      <SchemaViewer schema={schema} onClose={() => {}} defaultTab="relationships" />
    );
    await component.getByText("Main Relationship").click();

    // WHEN
    await component.getByRole("button", { name: "details", exact: true }).click();

    // THEN
    await expect
      .element(component.getByRole("tab", { name: "Sections" }))
      .toHaveAttribute("aria-selected", "true");
    await expect.element(component.getByText("Order weight1", { exact: true })).toBeVisible();
    expect(component.getByText("Order weight2000", { exact: true }).query()).toBeNull();
  });
});
