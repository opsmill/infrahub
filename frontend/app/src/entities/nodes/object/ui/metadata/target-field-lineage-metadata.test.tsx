import { describe, expect, it } from "vitest";

import type { LineageMetadata } from "@/entities/nodes/object/domain/model/node-metadata";

import { render } from "../../../../../../tests/components/render";
import {
  generateLineageMetadata,
  generateNodeCore,
  generateOwnersLineageMetadata,
} from "../../../../../../tests/fake/node";
import {
  generateAttributeSchema,
  generateRelationshipSchema,
} from "../../../../../../tests/fake/schema";
import { TargetFieldLineageMetadata } from "./target-field-lineage-metadata";

const descriptionSchema = generateAttributeSchema({ name: "description", label: "Description" });

const renderFieldLineageMetadata = (
  lineage: LineageMetadata | undefined,
  fieldSchema = descriptionSchema
) =>
  render(
    <>
      <p>Value of the field</p>
      <TargetFieldLineageMetadata fieldSchema={fieldSchema} lineage={lineage} />
    </>
  );

describe("TargetFieldLineageMetadata", () => {
  it("names the attribute that gives owners to the target objects", async () => {
    // GIVEN
    const lineage = generateOwnersLineageMetadata([generateNodeCore()]);

    // WHEN
    const component = await renderFieldLineageMetadata(lineage);

    // THEN
    await expect
      .element(
        component.getByRole("button", {
          name: "Description, given to target objects: Owner 1 Source 0",
          exact: true,
        })
      )
      .toBeVisible();
  });

  it("names the relationship that gives owners to the target objects", async () => {
    // GIVEN
    const tagsSchema = generateRelationshipSchema({ name: "tags", label: "Tags" });
    const lineage = generateOwnersLineageMetadata([generateNodeCore()]);

    // WHEN
    const component = await renderFieldLineageMetadata(lineage, tagsSchema);

    // THEN
    await expect
      .element(
        component.getByRole("button", {
          name: "Tags, given to target objects: Owner 1 Source 0",
          exact: true,
        })
      )
      .toBeVisible();
  });

  it("shows a field that gives no owner", async () => {
    // GIVEN
    const lineage = generateLineageMetadata({
      ownership: { status: "no-owner", origin: { from: "self" } },
    });

    // WHEN
    const component = await renderFieldLineageMetadata(lineage);

    // THEN
    await expect
      .element(
        component.getByRole("button", {
          name: "Description, given to target objects: Owner 0 Source 0",
          exact: true,
        })
      )
      .toBeVisible();
  });

  it("shows a field that gives only sources, with its owners as inherited", async () => {
    // GIVEN
    const lineage = generateLineageMetadata({
      ownership: { status: "not-set" },
      sources: { nodes: [generateNodeCore()], deletedIds: [] },
    });

    // WHEN
    const component = await renderFieldLineageMetadata(lineage);

    // THEN
    await expect
      .element(
        component.getByRole("button", {
          name: "Description, given to target objects: Owner inherited Source 1",
          exact: true,
        })
      )
      .toBeVisible();
  });

  it("says that inherited owners are the owners of the target object", async () => {
    // GIVEN
    const lineage = generateLineageMetadata({
      ownership: { status: "not-set" },
      sources: { nodes: [generateNodeCore()], deletedIds: [] },
    });
    const component = await renderFieldLineageMetadata(lineage);

    // WHEN
    await component.getByRole("button").click();

    // THEN
    await expect
      .element(component.getByText("Inherited: same as target object", { exact: true }))
      .toBeVisible();
  });

  it("shows a field that gives neither owners nor sources, with inherited owners and no source", async () => {
    // GIVEN
    const lineage = generateLineageMetadata({ ownership: { status: "not-set" } });

    // WHEN
    const component = await renderFieldLineageMetadata(lineage);

    // THEN
    await expect
      .element(
        component.getByRole("button", {
          name: "Description, given to target objects: Owner inherited Source 0",
          exact: true,
        })
      )
      .toBeVisible();
  });

  it("shows nothing for a field that the target objects do not have", async () => {
    // GIVEN
    const lineage = undefined;

    // WHEN
    const component = await renderFieldLineageMetadata(lineage);

    // THEN
    await expect.element(component.getByText("Value of the field")).toBeVisible();
    await expect.element(component.getByRole("button")).not.toBeInTheDocument();
  });

  it("shows nothing where owners do not apply", async () => {
    // GIVEN
    const lineage = generateLineageMetadata({
      ownership: null,
      sources: { nodes: [generateNodeCore()], deletedIds: [] },
    });

    // WHEN
    const component = await renderFieldLineageMetadata(lineage);

    // THEN
    await expect.element(component.getByText("Value of the field")).toBeVisible();
    await expect.element(component.getByRole("button")).not.toBeInTheDocument();
  });
});
