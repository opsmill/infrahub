import { Breadcrumbs } from "@infrahub/ui";
import { afterAll, beforeAll, describe, expect, test } from "vitest";

import { store } from "@/shared/stores";

import { BreadcrumbSchemaHierarchy } from "@/entities/navigation/ui/breadcrumbs/breadcrumb-schema-hierarchy";
import { genericSchemasAtom, nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { render } from "../../../../../tests/components/render";
import {
  generateGenericSchema,
  generateNodeSchema,
  generateRelationshipSchema,
} from "../../../../../tests/fake/schema";

const generateKindWithParent = (label: string, parentKind: string) =>
  generateNodeSchema({
    kind: `Location${label}`,
    label,
    hierarchy: "LocationGeneric",
    parent: parentKind,
    relationships: [
      generateRelationshipSchema({
        name: "parent",
        kind: "Hierarchy",
        peer: parentKind,
        cardinality: "one",
      }),
    ],
  });

const genericSchema = generateGenericSchema({ kind: "LocationGeneric", hierarchical: true });
const countrySchema = generateKindWithParent("Country", "LocationGeneric");
const citySchema = generateKindWithParent("City", "LocationCountry");
const regionSchema = generateKindWithParent("Region", "LocationRegion");
const siteSchema = generateKindWithParent("Site", "LocationRegion");
const roomSchema = generateKindWithParent("Room", "LocationRack");
const rackSchema = generateKindWithParent("Rack", "LocationFloor");
const floorSchema = generateKindWithParent("Floor", "LocationRoom");

describe("BreadcrumbSchemaHierarchy", () => {
  const initialGenericSchemas = store.get(genericSchemasAtom);
  const initialNodeSchemas = store.get(nodeSchemasAtom);

  beforeAll(() => {
    store.set(genericSchemasAtom, [genericSchema]);
    store.set(nodeSchemasAtom, [
      countrySchema,
      citySchema,
      regionSchema,
      siteSchema,
      roomSchema,
      rackSchema,
      floorSchema,
    ]);
  });

  afterAll(() => {
    store.set(genericSchemasAtom, initialGenericSchemas);
    store.set(nodeSchemasAtom, initialNodeSchemas);
  });

  test.each([
    { case: "the generic ends the trail", schema: citySchema, trail: ["Country", "City"] },
    { case: "a kind is its own parent", schema: regionSchema, trail: ["Region"] },
    { case: "an ancestor is its own parent", schema: siteSchema, trail: ["Region", "Site"] },
    { case: "the parents form a loop", schema: roomSchema, trail: ["Floor", "Rack", "Room"] },
  ])("shows each kind once when $case", async ({ schema, trail }) => {
    // GIVEN
    const breadcrumb = (
      <Breadcrumbs>
        <BreadcrumbSchemaHierarchy schema={schema} />
      </Breadcrumbs>
    );

    // WHEN
    const component = await render(breadcrumb);

    // THEN
    await expect.element(component.getByRole("link", { name: trail.at(-1) })).toBeVisible();
    const labels = component
      .getByRole("link")
      .elements()
      .map((link) => link.textContent);
    expect(labels).toEqual(trail);
  });
});
