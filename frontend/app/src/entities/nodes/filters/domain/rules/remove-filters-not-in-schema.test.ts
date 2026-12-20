import { describe, expect, it } from "vitest";

import type { Filter } from "@/entities/nodes/filters/domain/model/filter";

import {
  generateAttributeSchema,
  generateGenericSchema,
  generateRelationshipSchema,
} from "../../../../../../tests/fake/schema";
import { removeFiltersNotInSchema } from "./remove-filters-not-in-schema";

const mockSchema = generateGenericSchema({
  attributes: [
    generateAttributeSchema({ name: "attr1" }),
    generateAttributeSchema({ name: "attr2" }),
  ],
  relationships: [
    generateRelationshipSchema({ name: "rel1" }),
    generateRelationshipSchema({ name: "rel2" }),
  ],
});

describe("removeFiltersNotInSchema", () => {
  it("should return empty array for empty filters", () => {
    // GIVEN
    const filters: Filter[] = [];

    // WHEN
    const result = removeFiltersNotInSchema(filters, mockSchema);

    // THEN
    expect(result).toEqual([]);
  });

  it("should return empty array for schema without fields", () => {
    // GIVEN
    const schemaWithNoFields = generateGenericSchema({ attributes: [], relationships: [] });
    const filters: Filter[] = [{ name: "attr1__value", value: "test" }];

    // WHEN
    const result = removeFiltersNotInSchema(filters, schemaWithNoFields);

    // THEN
    expect(result).toEqual([]);
  });

  it("should keep filters matching schema attributes", () => {
    // GIVEN
    const filters: Filter[] = [{ name: "attr1__value", value: "test" }];

    // WHEN
    const result = removeFiltersNotInSchema(filters, mockSchema);

    // THEN
    expect(result).toEqual(filters);
  });

  it("should keep filters matching schema relationships", () => {
    // GIVEN
    const filters: Filter[] = [{ name: "rel1__value", value: "test" }];

    // WHEN
    const result = removeFiltersNotInSchema(filters, mockSchema);

    // THEN
    expect(result).toEqual(filters);
  });

  it("should remove filters not in schema", () => {
    // GIVEN
    const filters: Filter[] = [{ name: "nonexistent__value", value: "test" }];

    // WHEN
    const result = removeFiltersNotInSchema(filters, mockSchema);

    // THEN
    expect(result).toEqual([]);
  });

  it("should handle mix of matching and non-matching filters", () => {
    // GIVEN
    const filters: Filter[] = [
      { name: "attr1__value", value: "test" },
      { name: "nonexistent__value", value: "test" },
      { name: "rel2__value", value: "test" },
    ];
    const expectedFilters: Filter[] = [
      { name: "attr1__value", value: "test" },
      { name: "rel2__value", value: "test" },
    ];

    // WHEN
    const result = removeFiltersNotInSchema(filters, mockSchema);

    // THEN
    expect(result).toEqual(expectedFilters);
  });

  it("should handle schema with only attributes", () => {
    // GIVEN
    const schemaWithOnlyAttrs = generateGenericSchema({
      ...mockSchema,
      relationships: [],
    });
    const filters: Filter[] = [
      { name: "attr1__value", value: "test" },
      { name: "rel1__value", value: "test" },
    ];
    const expectedFilters: Filter[] = [{ name: "attr1__value", value: "test" }];

    // WHEN
    const result = removeFiltersNotInSchema(filters, schemaWithOnlyAttrs);

    // THEN
    expect(result).toEqual(expectedFilters);
  });

  it("should allow node_metadata prefixed filters through", () => {
    // GIVEN
    const filters: Filter[] = [
      { name: "node_metadata__created_at__after", value: "2025-01-01T00:00:00Z" },
      { name: "node_metadata__created_by__ids", value: ["user-1"] },
      { name: "attr1__value", value: "test" },
      { name: "nonexistent__value", value: "test" },
    ];
    const expectedFilters: Filter[] = [
      { name: "node_metadata__created_at__after", value: "2025-01-01T00:00:00Z" },
      { name: "node_metadata__created_by__ids", value: ["user-1"] },
      { name: "attr1__value", value: "test" },
    ];

    // WHEN
    const result = removeFiltersNotInSchema(filters, mockSchema);

    // THEN
    expect(result).toEqual(expectedFilters);
  });

  it("should handle schema with only relationships", () => {
    // GIVEN
    const schemaWithOnlyRels = generateGenericSchema({
      ...mockSchema,
      attributes: [],
    });
    const filters: Filter[] = [
      { name: "attr1__value", value: "test" },
      { name: "rel1__value", value: "test" },
    ];
    const expectedFilters: Filter[] = [{ name: "rel1__value", value: "test" }];

    // WHEN
    const result = removeFiltersNotInSchema(filters, schemaWithOnlyRels);

    // THEN
    expect(result).toEqual(expectedFilters);
  });

  it("keeps the owner and source filters of an attribute of the schema", () => {
    // GIVEN
    const filters: Filter[] = [
      { name: "attr1__owner__id", value: { id: "group-1", display_label: "Network team" } },
      { name: "attr2__source__id", value: { id: "repo-1", display_label: "netbox-sync" } },
    ];
    const expectedFilters: Filter[] = [
      { name: "attr1__owner__id", value: { id: "group-1", display_label: "Network team" } },
      { name: "attr2__source__id", value: { id: "repo-1", display_label: "netbox-sync" } },
    ];

    // WHEN
    const result = removeFiltersNotInSchema(filters, mockSchema);

    // THEN
    expect(result).toEqual(expectedFilters);
  });

  it("removes the owner and source filters of an attribute that the schema does not have", () => {
    // GIVEN
    const filters: Filter[] = [
      { name: "attr3__owner__id", value: { id: "group-1", display_label: "Network team" } },
      { name: "attr3__source__id", value: { id: "repo-1", display_label: "netbox-sync" } },
    ];

    // WHEN
    const result = removeFiltersNotInSchema(filters, mockSchema);

    // THEN
    expect(result).toEqual([]);
  });

  it("keeps the filters on the owners and on the sources of the nodes", () => {
    // GIVEN
    const filters: Filter[] = [
      { name: "node_metadata__owners__ids", value: [{ id: "group-1" }] },
      { name: "node_metadata__sources__ids", value: [{ id: "repo-1" }] },
    ];
    const expectedFilters: Filter[] = [
      { name: "node_metadata__owners__ids", value: [{ id: "group-1" }] },
      { name: "node_metadata__sources__ids", value: [{ id: "repo-1" }] },
    ];

    // WHEN
    const result = removeFiltersNotInSchema(filters, mockSchema);

    // THEN
    expect(result).toEqual(expectedFilters);
  });
});
