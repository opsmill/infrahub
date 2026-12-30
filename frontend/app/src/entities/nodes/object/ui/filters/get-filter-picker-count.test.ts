import { describe, expect, it } from "vitest";

import type { Filter } from "@/entities/nodes/filters/domain/model/filter";
import { getFilterDefinitions } from "@/entities/nodes/object/ui/filters/get-filter-definitions";
import { getFilterPickerCount } from "@/entities/nodes/object/ui/filters/get-filter-picker-count";

import {
  generateAttributeSchema,
  generateNodeSchema,
  generateRelationshipSchema,
} from "../../../../../../tests/fake/schema";

describe("getFilterPickerCount", () => {
  it("counts filters matching schema attributes", () => {
    // GIVEN
    const schema = generateNodeSchema({
      attributes: [
        generateAttributeSchema({ name: "name" }),
        generateAttributeSchema({ name: "status" }),
      ],
    });
    const filters: Filter[] = [
      { name: "name__value", value: "test" },
      { name: "status__value", value: "active" },
    ];

    // WHEN
    const result = getFilterPickerCount(getFilterDefinitions(schema), filters);

    // THEN
    expect(result).toBe(2);
  });

  it("counts filters matching schema relationships", () => {
    // GIVEN
    const schema = generateNodeSchema({
      relationships: [generateRelationshipSchema({ name: "parent" })],
    });
    const filters: Filter[] = [{ name: "parent__ids", value: ["some-id"] }];

    // WHEN
    const result = getFilterPickerCount(getFilterDefinitions(schema), filters);

    // THEN
    expect(result).toBe(1);
  });

  it("counts metadata filters", () => {
    // GIVEN
    const schema = generateNodeSchema();
    const filters: Filter[] = [
      { name: "node_metadata__created_at__after", value: "2024-01-01" },
      { name: "node_metadata__updated_by__ids", value: ["id"] },
    ];

    // WHEN
    const result = getFilterPickerCount(getFilterDefinitions(schema), filters);

    // THEN
    expect(result).toBe(2);
  });

  it("excludes non-menu filters", () => {
    // GIVEN
    const schema = generateNodeSchema({
      attributes: [generateAttributeSchema({ name: "name" })],
    });
    const filters: Filter[] = [
      { name: "name__value", value: "test" },
      { name: "include_available", value: true },
      { name: "order", value: "name__asc" },
      { name: "group_type__value", value: "default" },
    ];

    // WHEN
    const result = getFilterPickerCount(getFilterDefinitions(schema), filters);

    // THEN
    expect(result).toBe(1);
  });

  it("does not false-match field name prefixes", () => {
    // GIVEN
    const schema = generateNodeSchema({
      attributes: [generateAttributeSchema({ name: "name" })],
    });
    const filters: Filter[] = [{ name: "namespace__value", value: "test" }];

    // WHEN
    const result = getFilterPickerCount(getFilterDefinitions(schema), filters);

    // THEN
    expect(result).toBe(0);
  });

  it("returns 0 when no filters match menu fields", () => {
    // GIVEN
    const schema = generateNodeSchema();
    const filters: Filter[] = [
      { name: "include_available", value: false },
      { name: "order", value: "name__asc" },
    ];

    // WHEN
    const result = getFilterPickerCount(getFilterDefinitions(schema), filters);

    // THEN
    expect(result).toBe(0);
  });

  it("counts the value, owner and source filters of one attribute as three filters", () => {
    // GIVEN
    const schema = generateNodeSchema({
      attributes: [generateAttributeSchema({ name: "name" })],
    });
    const filters: Filter[] = [
      { name: "name__value", value: "atl" },
      { name: "name__owner__id", value: { id: "group-1", display_label: "Network team" } },
      { name: "name__source__id", value: { id: "repo-1", display_label: "netbox-sync" } },
    ];

    // WHEN
    const result = getFilterPickerCount(getFilterDefinitions(schema), filters);

    // THEN
    expect(result).toBe(3);
  });

  it("counts the filters on the owners and on the sources of the nodes", () => {
    // GIVEN
    const schema = generateNodeSchema();
    const filters: Filter[] = [
      { name: "node_metadata__owners__ids", value: [{ id: "group-1", display_label: "Network" }] },
      { name: "node_metadata__sources__ids", value: [{ id: "repo-1", display_label: "netbox" }] },
    ];

    // WHEN
    const result = getFilterPickerCount(getFilterDefinitions(schema), filters);

    // THEN
    expect(result).toBe(2);
  });
});
