import { describe, expect, it } from "vitest";

import {
  isFieldFiltered,
  isFieldValueFilter,
} from "@/entities/nodes/filters/domain/rules/is-field-filtered";

describe("isFieldFiltered", () => {
  it("returns true for exact field name match", () => {
    // GIVEN
    const filter = { name: "status", value: "active" };

    // WHEN
    const result = isFieldFiltered(filter, "status");

    // THEN
    expect(result).toBe(true);
  });

  it("returns true when filter name starts with fieldName followed by '__'", () => {
    // GIVEN
    const filter = { name: "status__value", value: "active" };

    // WHEN
    const result = isFieldFiltered(filter, "status");

    // THEN
    expect(result).toBe(true);
  });

  it("returns false when filter does not match the field", () => {
    // GIVEN
    const filter = { name: "name__value", value: "test" };

    // WHEN
    const result = isFieldFiltered(filter, "status");

    // THEN
    expect(result).toBe(false);
  });

  it("does not false-match field name prefixes", () => {
    // GIVEN
    const filter = { name: "namespace__value", value: "test" };

    // WHEN
    const result = isFieldFiltered(filter, "name");

    // THEN
    expect(result).toBe(false);
  });

  it.each(["status__owner__id", "status__source__id"])(
    "returns true for %s, the filter on the owner or the source of the field",
    (name) => {
      // GIVEN
      const filter = { name, value: { id: "group-1", display_label: "Network team" } };

      // WHEN
      const result = isFieldFiltered(filter, "status");

      // THEN
      expect(result).toBe(true);
    }
  );
});

describe("isFieldValueFilter", () => {
  it.each(["status__value", "status__values", "status__isnull", "status__ids"])(
    "returns true for %s, a filter on the value of the field",
    (name) => {
      // GIVEN
      const filter = { name, value: "active" };

      // WHEN
      const result = isFieldValueFilter(filter, "status");

      // THEN
      expect(result).toBe(true);
    }
  );

  it.each(["status__owner__id", "status__source__id"])(
    "returns false for %s, the filter on the owner or the source of the field",
    (name) => {
      // GIVEN
      const filter = { name, value: { id: "group-1", display_label: "Network team" } };

      // WHEN
      const result = isFieldValueFilter(filter, "status");

      // THEN
      expect(result).toBe(false);
    }
  );

  it("returns false for the filter of another field", () => {
    // GIVEN
    const filter = { name: "status_code__value", value: "200" };

    // WHEN
    const result = isFieldValueFilter(filter, "status");

    // THEN
    expect(result).toBe(false);
  });

  it("returns true for the value filter of a field named owner", () => {
    // GIVEN
    const filter = { name: "owner__value", value: "network" };

    // WHEN
    const result = isFieldValueFilter(filter, "owner");

    // THEN
    expect(result).toBe(true);
  });

  it("returns false for the owner filter of a field named owner", () => {
    // GIVEN
    const filter = { name: "owner__owner__id", value: { id: "group-1" } };

    // WHEN
    const result = isFieldValueFilter(filter, "owner");

    // THEN
    expect(result).toBe(false);
  });
});
