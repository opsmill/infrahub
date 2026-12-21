import { describe, expect, it } from "vitest";

import {
  getFieldLineageMetadataFilterName,
  parseFilterName,
} from "@/entities/nodes/filters/domain/rules/filter-name";

describe("getFieldLineageMetadataFilterName", () => {
  it.each([
    { lineageMetadataKey: "owner" as const, expected: "name__owner__id" },
    { lineageMetadataKey: "source" as const, expected: "name__source__id" },
  ])("names the $lineageMetadataKey filter of a field", ({ lineageMetadataKey, expected }) => {
    // GIVEN
    const fieldName = "name";

    // WHEN
    const result = getFieldLineageMetadataFilterName(fieldName, lineageMetadataKey);

    // THEN
    expect(result).toBe(expected);
  });
});

describe("parseFilterName", () => {
  it.each([
    { name: "name__value", fieldName: "name", operator: "value" },
    { name: "tags__ids", fieldName: "tags", operator: "ids" },
    { name: "description__isnull", fieldName: "description", operator: "isnull" },
    {
      name: "node_metadata__created_by__ids",
      fieldName: "node_metadata__created_by",
      operator: "ids",
    },
    { name: "node_metadata__owners__ids", fieldName: "node_metadata__owners", operator: "ids" },
    { name: "node_metadata__sources__ids", fieldName: "node_metadata__sources", operator: "ids" },
  ])("splits $name into its field and its last segment", ({ name, fieldName, operator }) => {
    // GIVEN
    const filterName = name;

    // WHEN
    const result = parseFilterName(filterName);

    // THEN
    expect(result).toEqual({ fieldName, operator, lineageMetadataKey: null });
  });

  it.each([
    {
      name: "name__owner__id",
      fieldName: "name",
      operator: "owner__id",
      lineageMetadataKey: "owner",
    },
    {
      name: "name__source__id",
      fieldName: "name",
      operator: "source__id",
      lineageMetadataKey: "source",
    },
    {
      name: "owner__owner__id",
      fieldName: "owner",
      operator: "owner__id",
      lineageMetadataKey: "owner",
    },
    {
      name: "source__source__id",
      fieldName: "source",
      operator: "source__id",
      lineageMetadataKey: "source",
    },
  ])("reads $name as the $lineageMetadataKey of the field $fieldName", (expected) => {
    // GIVEN
    const filterName = expected.name;

    // WHEN
    const result = parseFilterName(filterName);

    // THEN
    expect(result).toEqual({
      fieldName: expected.fieldName,
      operator: expected.operator,
      lineageMetadataKey: expected.lineageMetadataKey,
    });
  });

  it.each([
    { name: "owner__value", fieldName: "owner", operator: "value" },
    { name: "source__isnull", fieldName: "source", operator: "isnull" },
    { name: "owner__id", fieldName: "owner", operator: "id" },
    { name: "source__id", fieldName: "source", operator: "id" },
    { name: "owner__ids", fieldName: "owner", operator: "ids" },
  ])("does not read $name, on a field named as a lineage key, as a lineage filter", (expected) => {
    // GIVEN
    const filterName = expected.name;

    // WHEN
    const result = parseFilterName(filterName);

    // THEN
    expect(result).toEqual({
      fieldName: expected.fieldName,
      operator: expected.operator,
      lineageMetadataKey: null,
    });
  });

  it.each(["order", "", "__value", "name__", "__owner__id", "__"])(
    "returns null for %j, which has no field or no operator",
    (name) => {
      // GIVEN
      const filterName = name;

      // WHEN
      const result = parseFilterName(filterName);

      // THEN
      expect(result).toBeNull();
    }
  );
});
