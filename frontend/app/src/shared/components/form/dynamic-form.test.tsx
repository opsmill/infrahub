import { describe, expect, test, vi } from "vitest";

import DynamicForm from "@/shared/components/form/dynamic-form";
import type { DynamicFieldProps, FormFieldValue } from "@/shared/components/form/type";
import { getFormFieldsFromSchema } from "@/shared/components/form/utils/getFormFieldsFromSchema";
import { isRequired } from "@/shared/components/form/utils/validation";

import type { AttributeSchema } from "@/entities/schema/domain/model/schema";

import { render } from "../../../../tests/components/render";
import { buildFormField } from "../../../../tests/fake/form";
import {
  generateAttributeSchema,
  generateDetailsSectionSchema,
  generateProfileSchema,
  generateSectionSchema,
  generateTemplateSchema,
} from "../../../../tests/fake/schema";

function buildAttributeField(
  name: string,
  attributeOverride: Partial<AttributeSchema> = {},
  fieldOverride: Partial<DynamicFieldProps> = {}
): DynamicFieldProps {
  return buildFormField({
    name,
    label: name,
    defaultValue: { source: { type: "user" }, value: `${name} value` },
    rules: {},
    unique: false,
    attribute: generateAttributeSchema({ name, label: name, ...attributeOverride }),
    ...fieldOverride,
  } as Partial<DynamicFieldProps>);
}

const details = generateDetailsSectionSchema();
const lacp = generateSectionSchema({ name: "lacp", label: "LACP", order_weight: 2000 });
const layer2 = generateSectionSchema({ name: "layer2", label: "Layer 2", order_weight: 1000 });
const sections = [details, lacp, layer2];

const fields = [
  buildAttributeField("mode", { section: "lacp" }),
  buildAttributeField("name"),
  buildAttributeField("vlan", { section: "layer2" }),
];

const regionTitles = (component: Awaited<ReturnType<typeof render>>) =>
  component
    .getByRole("region")
    .elements()
    .map((region) => region.querySelector("h2")?.textContent);

describe("DynamicForm", () => {
  test("renders a flat list without sections", async () => {
    // GIVEN
    const props = { fields };

    // WHEN
    const component = await render(<DynamicForm {...props} />);

    // THEN
    await expect.element(component.getByLabelText("mode")).toBeVisible();
    expect(component.getByRole("region").elements()).toHaveLength(0);
  });

  test("renders a flat list when the kind has only the Details section", async () => {
    // GIVEN
    const detailsFields = [buildAttributeField("name"), buildAttributeField("description")];

    // WHEN
    const component = await render(<DynamicForm fields={detailsFields} sections={[details]} />);

    // THEN
    await expect.element(component.getByLabelText("description")).toBeVisible();
    expect(component.getByRole("region").elements()).toHaveLength(0);
  });

  test("renders one panel per section in order weight order, Details first", async () => {
    // GIVEN
    const props = { fields, sections };

    // WHEN
    const component = await render(<DynamicForm {...props} />);

    // THEN
    await expect.element(component.getByRole("region", { name: "LACP" })).toBeVisible();
    expect(regionTitles(component)).toEqual(["Details", "Layer 2", "LACP"]);
  });

  test("puts each field in the panel of its section", async () => {
    // GIVEN
    const props = { fields, sections };

    // WHEN
    const component = await render(<DynamicForm {...props} />);

    // THEN
    await expect
      .element(component.getByRole("region", { name: "Details" }).getByLabelText("name"))
      .toBeVisible();
    await expect
      .element(component.getByRole("region", { name: "Layer 2" }).getByLabelText("vlan"))
      .toBeVisible();
    await expect
      .element(component.getByRole("region", { name: "LACP" }).getByLabelText("mode"))
      .toBeVisible();
  });

  test("renders no Details panel when every field is in another section", async () => {
    // GIVEN
    const sectionedFields = fields.filter((field) => field.name !== "name");

    // WHEN
    const component = await render(<DynamicForm fields={sectionedFields} sections={sections} />);

    // THEN
    expect(regionTitles(component)).toEqual(["Layer 2", "LACP"]);
  });

  test("renders the Profile panel of a profile above Details", async () => {
    // GIVEN
    const profileSchema = generateProfileSchema({
      sections: [
        details,
        generateSectionSchema({
          name: "builtin_profile",
          label: "Profile",
          order_weight: -100,
          collapsible: false,
          builtin: true,
        }),
        layer2,
      ],
      attributes: [
        generateAttributeSchema({
          name: "profile_name",
          label: "Profile Name",
          order_weight: 100,
          section: "builtin_profile",
        }),
        generateAttributeSchema({
          name: "profile_priority",
          label: "Profile Priority",
          kind: "Number",
          order_weight: 200,
          section: "builtin_profile",
        }),
        generateAttributeSchema({ name: "name", label: "Name", order_weight: 300 }),
        generateAttributeSchema({
          name: "vlan",
          label: "VLAN",
          order_weight: 400,
          section: "layer2",
        }),
      ],
      relationships: [],
    });

    // WHEN
    const component = await render(
      <DynamicForm
        fields={getFormFieldsFromSchema({ schema: profileSchema })}
        sections={profileSchema.sections}
      />
    );

    // THEN
    const profile = component.getByRole("region", { name: "Profile", exact: true });
    await expect.element(profile.getByLabelText("Profile Name")).toBeVisible();
    await expect.element(profile.getByLabelText("Profile Priority")).toBeVisible();
    expect(regionTitles(component)).toEqual(["Profile", "Details", "Layer 2"]);
  });

  test("renders the Template panel of an object template above Details", async () => {
    // GIVEN
    const templateSchema = generateTemplateSchema({
      sections: [
        details,
        generateSectionSchema({
          name: "builtin_template",
          label: "Template",
          order_weight: -100,
          collapsible: false,
          builtin: true,
        }),
        layer2,
      ],
      attributes: [
        generateAttributeSchema({
          name: "template_name",
          label: "Template Name",
          order_weight: 100,
          section: "builtin_template",
        }),
        generateAttributeSchema({ name: "name", label: "Name", order_weight: 300 }),
        generateAttributeSchema({
          name: "vlan",
          label: "VLAN",
          order_weight: 400,
          section: "layer2",
        }),
      ],
      relationships: [],
    });

    // WHEN
    const component = await render(
      <DynamicForm
        fields={getFormFieldsFromSchema({ schema: templateSchema })}
        sections={templateSchema.sections}
      />
    );

    // THEN
    const template = component.getByRole("region", { name: "Template", exact: true });
    await expect.element(template.getByLabelText("Template Name")).toBeVisible();
    expect(regionTitles(component)).toEqual(["Template", "Details", "Layer 2"]);
  });

  test("renders no panel for a section whose fields are all left out of the form", async () => {
    // GIVEN
    const fieldsWithoutVlan = fields.filter((field) => field.name !== "vlan");

    // WHEN
    const component = await render(<DynamicForm fields={fieldsWithoutVlan} sections={sections} />);

    // THEN
    await expect.element(component.getByRole("region", { name: "LACP" })).toBeVisible();
    expect(component.getByRole("region", { name: "Layer 2" }).elements()).toHaveLength(0);
  });

  test("keeps the panel of a collapsed section expanded", async () => {
    // GIVEN
    const collapsedLacp = generateSectionSchema({ name: "lacp", label: "LACP", collapsed: true });

    // WHEN
    const component = await render(
      <DynamicForm fields={fields} sections={[details, collapsedLacp]} />
    );

    // THEN
    const region = component.getByRole("region", { name: "LACP" });
    await expect.element(region.getByLabelText("mode")).toBeVisible();
    expect(region.getByRole("button", { name: "LACP" }).elements()).toHaveLength(0);
  });

  test("renders a display extra field inside its panel", async () => {
    // GIVEN
    const extraField = buildAttributeField("rate", { section: "lacp", display: "extra" });

    // WHEN
    const component = await render(
      <DynamicForm fields={[...fields, extraField]} sections={sections} />
    );

    // THEN
    await expect
      .element(component.getByRole("region", { name: "LACP" }).getByLabelText("rate"))
      .toBeVisible();
  });

  test("submits the value of every field across the panels", async () => {
    // GIVEN
    const onSubmit = vi.fn<(data: Record<string, FormFieldValue>) => void>();
    const component = await render(
      <DynamicForm fields={fields} sections={sections} onSubmit={onSubmit} />
    );

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await vi.waitFor(() =>
      expect(onSubmit).toHaveBeenCalledWith(
        Object.fromEntries(fields.map((field) => [field.name, field.defaultValue]))
      )
    );
  });

  test("shows a validation error inside its panel", async () => {
    // GIVEN
    const requiredField = buildAttributeField("mode", { section: "lacp" }, {
      defaultValue: { source: null, value: null },
      rules: { validate: { required: isRequired } },
    } as Partial<DynamicFieldProps>);
    const onSubmit = vi.fn<(data: Record<string, FormFieldValue>) => void>();
    const component = await render(
      <DynamicForm fields={[requiredField]} sections={[details, lacp]} onSubmit={onSubmit} />
    );

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect
      .element(component.getByRole("region", { name: "LACP" }).getByText("Required"))
      .toBeVisible();
    expect(onSubmit).not.toHaveBeenCalled();
  });
});
