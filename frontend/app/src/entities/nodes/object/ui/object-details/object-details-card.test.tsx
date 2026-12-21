import { describe, expect, it } from "vitest";

import type { NodeObjectWithMetadata } from "@/entities/nodes/object/domain/model/node";
import { ObjectDetailsCard } from "@/entities/nodes/object/ui/object-details/object-details-card";

import { render } from "../../../../../../tests/components/render";
import { generateNodeAttributeWithMetadata } from "../../../../../../tests/fake/node";
import { generatePermission } from "../../../../../../tests/fake/permission";
import {
  generateAttributeSchema,
  generateDetailsSectionSchema,
  generateNodeSchema,
  generateSectionSchema,
} from "../../../../../../tests/fake/schema";

const permission = generatePermission();

const lacpSection = generateSectionSchema({ name: "lacp", label: "LACP" });

const profileSection = generateSectionSchema({
  name: "builtin_profile",
  label: "Profile",
  description: "Name and priority of the profile",
  order_weight: -100,
  collapsible: false,
  builtin: true,
});

const schemaWithCommit = generateNodeSchema({
  attributes: [generateAttributeSchema({ name: "commit", label: "Commit", order_weight: 1000 })],
  relationships: [],
});

const objectData: NodeObjectWithMetadata = {
  id: "repository-1",
  display_label: "Test repository",
  __typename: "CoreRepository",
  commit: generateNodeAttributeWithMetadata({ value: "abc1234" }),
};

const schemaWithExtraField = generateNodeSchema({
  attributes: [
    generateAttributeSchema({ name: "commit", label: "Commit", order_weight: 1000 }),
    generateAttributeSchema({
      name: "internal_status",
      label: "Internal status",
      order_weight: 2000,
      display: "extra",
    }),
  ],
  relationships: [],
});

const objectDataWithExtraField: NodeObjectWithMetadata = {
  ...objectData,
  internal_status: generateNodeAttributeWithMetadata({ value: "active" }),
};

describe("ObjectDetailsCard", () => {
  it("names itself 'Details' and carries the shared test id when given neither", async () => {
    // GIVEN
    const props = { objectSchema: schemaWithCommit, objectData, permission };

    // WHEN
    const component = await render(<ObjectDetailsCard {...props} />);

    // THEN
    await expect.element(component.getByRole("region", { name: "Details" })).toBeVisible();
    await expect.element(component.getByTestId("object-details")).toBeVisible();
  });

  it("takes its accessible name from the text of a title made of several elements", async () => {
    // GIVEN
    const title = (
      <>
        On this branch
        <span>main</span>
      </>
    );

    // WHEN
    const component = await render(
      <ObjectDetailsCard
        title={title}
        objectSchema={schemaWithCommit}
        objectData={objectData}
        permission={permission}
      />
    );

    // THEN
    await expect
      .element(component.getByRole("region", { name: "On this branch main" }))
      .toBeVisible();
    await expect
      .element(component.getByRole("heading", { level: 2, name: "On this branch main" }))
      .toBeVisible();
  });

  it("renders the fields of the schema it is given", async () => {
    // GIVEN
    const props = { objectSchema: schemaWithCommit, objectData, permission };

    // WHEN
    const component = await render(<ObjectDetailsCard {...props} />);

    // THEN
    await expect.element(component.getByText("Commit", { exact: true })).toBeVisible();
  });

  it("gives two cards on the same page distinct accessible names", async () => {
    // GIVEN
    const props = { objectSchema: schemaWithCommit, objectData, permission };

    // WHEN
    const component = await render(
      <>
        <ObjectDetailsCard {...props} />
        <ObjectDetailsCard title="On this branch" {...props} />
      </>
    );

    // THEN
    await expect.element(component.getByRole("region", { name: "Details" })).toBeVisible();
    await expect.element(component.getByRole("region", { name: "On this branch" })).toBeVisible();
  });

  it("hides the extra fields and offers the Extra button", async () => {
    // GIVEN
    const props = {
      objectSchema: schemaWithExtraField,
      objectData: objectDataWithExtraField,
      permission,
    };

    // WHEN
    const component = await render(<ObjectDetailsCard {...props} />);

    // THEN
    await expect.element(component.getByRole("button", { name: "Extra" })).toBeVisible();
    expect(component.getByText("Internal status", { exact: true }).elements()).toHaveLength(0);
  });

  it("shows the extra fields when the Extra button is pressed", async () => {
    // GIVEN
    const component = await render(
      <ObjectDetailsCard
        objectSchema={schemaWithExtraField}
        objectData={objectDataWithExtraField}
        permission={permission}
      />
    );

    // WHEN
    await component.getByRole("button", { name: "Extra" }).click();

    // THEN
    await expect.element(component.getByText("Internal status", { exact: true })).toBeVisible();
  });

  it("offers no Extra button for a schema that has no extra field", async () => {
    // GIVEN
    const props = { objectSchema: schemaWithCommit, objectData, permission };

    // WHEN
    const component = await render(<ObjectDetailsCard {...props} />);

    // THEN
    await expect.element(component.getByText("Commit", { exact: true })).toBeVisible();
    expect(component.getByRole("button", { name: "Extra" }).elements()).toHaveLength(0);
  });

  it("starts collapsed when its section is collapsed", async () => {
    // GIVEN
    const section = { ...lacpSection, collapsed: true };

    // WHEN
    const component = await render(
      <ObjectDetailsCard
        section={section}
        objectSchema={schemaWithCommit}
        objectData={objectData}
        permission={permission}
      />
    );

    // THEN
    await expect.element(component.getByRole("region", { name: "LACP" })).toBeVisible();
    await expect
      .element(component.getByRole("button", { name: "LACP" }))
      .toHaveAttribute("aria-expanded", "false");
    await expect.element(component.getByText("Commit", { exact: true })).not.toBeVisible();
  });

  it("expands a collapsed card when the header button is pressed", async () => {
    // GIVEN
    const component = await render(
      <ObjectDetailsCard
        section={{ ...lacpSection, collapsed: true }}
        objectSchema={schemaWithCommit}
        objectData={objectData}
        permission={permission}
      />
    );

    // WHEN
    await component.getByRole("button", { name: "LACP" }).click();

    // THEN
    await expect
      .element(component.getByRole("button", { name: "LACP" }))
      .toHaveAttribute("aria-expanded", "true");
    await expect.element(component.getByText("Commit", { exact: true })).toBeVisible();
  });

  it("has no collapse button and stays expanded when its section is not collapsible", async () => {
    // GIVEN
    const section = { ...profileSection, collapsed: true };

    // WHEN
    const component = await render(
      <ObjectDetailsCard
        section={section}
        objectSchema={schemaWithCommit}
        objectData={objectData}
        permission={permission}
      />
    );

    // THEN
    const card = component.getByRole("region", { name: "Profile" });
    await expect.element(card).toHaveAttribute("data-testid", "object-details-section");
    await expect.element(card).toHaveAttribute("data-section", "builtin_profile");
    await expect.element(component.getByText("Name and priority of the profile")).toBeVisible();
    expect(component.getByRole("button", { name: "Profile" }).elements()).toHaveLength(0);
    await expect.element(component.getByText("Commit", { exact: true })).toBeVisible();
  });

  it("carries the shared test id and no collapse button for the Details section", async () => {
    // GIVEN
    const section = generateDetailsSectionSchema();

    // WHEN
    const component = await render(
      <ObjectDetailsCard
        section={section}
        objectSchema={schemaWithCommit}
        objectData={objectData}
        permission={permission}
      />
    );

    // THEN
    await expect.element(component.getByTestId("object-details")).toHaveAccessibleName("Details");
    expect(component.getByRole("button", { name: "Details" }).elements()).toHaveLength(0);
  });

  it("has no button in its title when given no section", async () => {
    // GIVEN
    const title = "LACP";

    // WHEN
    const component = await render(
      <ObjectDetailsCard
        title={title}
        objectSchema={schemaWithCommit}
        objectData={objectData}
        permission={permission}
      />
    );

    // THEN
    await expect.element(component.getByRole("region", { name: "LACP" })).toBeVisible();
    expect(component.getByRole("button", { name: "LACP" }).elements()).toHaveLength(0);
    await expect.element(component.getByText("Commit", { exact: true })).toBeVisible();
  });

  it("shows the description under the title outside the button and points aria-describedby at it", async () => {
    // GIVEN
    const section = { ...lacpSection, description: "Link aggregation settings" };

    // WHEN
    const component = await render(
      <ObjectDetailsCard
        section={section}
        objectSchema={schemaWithCommit}
        objectData={objectData}
        permission={permission}
      />
    );

    // THEN
    const description = component.getByText("Link aggregation settings");
    await expect.element(description).toBeVisible();
    await expect.element(component.getByRole("region", { name: "LACP" })).toBeVisible();
    await expect.element(component.getByRole("heading", { level: 2, name: "LACP" })).toBeVisible();
    const trigger = component.getByRole("button", { name: "LACP" });
    await expect.element(trigger).toHaveAccessibleDescription("Link aggregation settings");
    expect(trigger.element().contains(description.element())).toBe(false);
    expect(
      component.getByRole("heading", { level: 2 }).element().contains(description.element())
    ).toBe(false);
  });

  it("shows the Extra button only on the card whose fields include an extra field", async () => {
    // GIVEN
    const layer2Section = generateSectionSchema({ name: "layer2", label: "Layer 2" });

    // WHEN
    const component = await render(
      <>
        <ObjectDetailsCard
          section={lacpSection}
          objectSchema={schemaWithExtraField}
          objectData={objectDataWithExtraField}
          permission={permission}
        />
        <ObjectDetailsCard
          section={layer2Section}
          objectSchema={schemaWithCommit}
          objectData={objectData}
          permission={permission}
        />
      </>
    );

    // THEN
    const lacp = component.getByRole("region", { name: "LACP" });
    const layer2 = component.getByRole("region", { name: "Layer 2" });
    await expect.element(lacp.getByRole("button", { name: "Extra" })).toBeVisible();
    expect(layer2.getByRole("button", { name: "Extra" }).elements()).toHaveLength(0);
  });

  it("keeps a collapsible card expanded when its Extra button is pressed", async () => {
    // GIVEN
    const component = await render(
      <ObjectDetailsCard
        section={lacpSection}
        objectSchema={schemaWithExtraField}
        objectData={objectDataWithExtraField}
        permission={permission}
      />
    );

    // WHEN
    await component.getByRole("button", { name: "Extra" }).click();

    // THEN
    await expect.element(component.getByText("Internal status", { exact: true })).toBeVisible();
    await expect
      .element(component.getByRole("button", { name: "LACP" }))
      .toHaveAttribute("aria-expanded", "true");
  });

  it("hides the Extra button while the card is collapsed", async () => {
    // GIVEN
    const section = { ...lacpSection, collapsed: true };

    // WHEN
    const component = await render(
      <ObjectDetailsCard
        section={section}
        objectSchema={schemaWithExtraField}
        objectData={objectDataWithExtraField}
        permission={permission}
      />
    );

    // THEN
    await expect.element(component.getByRole("button", { name: "LACP" })).toBeVisible();
    expect(component.getByRole("button", { name: "Extra" }).elements()).toHaveLength(0);
  });

  it("shows the Extra button once a collapsed card is expanded", async () => {
    // GIVEN
    const component = await render(
      <ObjectDetailsCard
        section={{ ...lacpSection, collapsed: true }}
        objectSchema={schemaWithExtraField}
        objectData={objectDataWithExtraField}
        permission={permission}
      />
    );

    // WHEN
    await component.getByRole("button", { name: "LACP" }).click();

    // THEN
    await expect.element(component.getByRole("button", { name: "Extra" })).toBeVisible();
  });

  it("carries the section test id and the section name when given a section", async () => {
    // GIVEN
    const section = lacpSection;

    // WHEN
    const component = await render(
      <ObjectDetailsCard
        section={section}
        objectSchema={schemaWithCommit}
        objectData={objectData}
        permission={permission}
      />
    );

    // THEN
    const card = component.getByTestId("object-details-section");
    await expect.element(card).toHaveAttribute("data-section", "lacp");
    expect(card.element()).toBe(component.getByRole("region", { name: "LACP" }).element());
    expect(component.getByTestId("object-details").elements()).toHaveLength(0);
  });

  it("shows only the fields it is given by name", async () => {
    // GIVEN
    const schema = generateNodeSchema({
      attributes: [
        ...(schemaWithExtraField.attributes ?? []),
        generateAttributeSchema({ name: "description", label: "Description", order_weight: 3000 }),
      ],
      relationships: [],
    });
    const data: NodeObjectWithMetadata = {
      ...objectDataWithExtraField,
      description: generateNodeAttributeWithMetadata({ value: "Uplink" }),
    };

    // WHEN
    const component = await render(
      <ObjectDetailsCard
        fieldNames={["commit"]}
        objectSchema={schema}
        objectData={data}
        permission={permission}
      />
    );

    // THEN
    await expect.element(component.getByText("Commit", { exact: true })).toBeVisible();
    expect(component.getByText("Description", { exact: true }).elements()).toHaveLength(0);
    expect(component.getByRole("button", { name: "Extra" }).elements()).toHaveLength(0);
  });
});
