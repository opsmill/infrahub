import { describe, expect, it } from "vitest";

import type { Filter } from "@/entities/nodes/filters/domain/model/filter";
import { upsertFilter } from "@/entities/nodes/filters/domain/rules/upsert-filter";

const NEW_FILTER: Filter = { name: "name__value", value: "atl" };
const isNameFilter = (filter: Filter) => filter.name.startsWith("name__");

describe("upsertFilter", () => {
  it("adds the filter at the end when it replaces none", () => {
    // GIVEN
    const filters: Filter[] = [{ name: "status__value", value: "active" }];

    // WHEN
    const result = upsertFilter(filters, NEW_FILTER, isNameFilter);

    // THEN
    expect(result).toEqual([{ name: "status__value", value: "active" }, NEW_FILTER]);
  });

  it("adds the filter to an empty list", () => {
    // GIVEN
    const filters: Filter[] = [];

    // WHEN
    const result = upsertFilter(filters, NEW_FILTER, isNameFilter);

    // THEN
    expect(result).toEqual([NEW_FILTER]);
  });

  it("puts the filter where the filter it replaces was", () => {
    // GIVEN
    const filters: Filter[] = [
      { name: "name__isnull", value: true },
      { name: "status__value", value: "active" },
    ];

    // WHEN
    const result = upsertFilter(filters, NEW_FILTER, isNameFilter);

    // THEN
    expect(result).toEqual([NEW_FILTER, { name: "status__value", value: "active" }]);
  });

  it("keeps one filter when it replaces several", () => {
    // GIVEN
    const filters: Filter[] = [
      { name: "status__value", value: "active" },
      { name: "name__isnull", value: true },
      { name: "role__value", value: "edge" },
      { name: "name__values", value: ["atl", "den"] },
    ];

    // WHEN
    const result = upsertFilter(filters, NEW_FILTER, isNameFilter);

    // THEN
    expect(result).toEqual([
      { name: "status__value", value: "active" },
      NEW_FILTER,
      { name: "role__value", value: "edge" },
    ]);
  });

  it("does not change the list it receives", () => {
    // GIVEN
    const filters: Filter[] = [{ name: "name__isnull", value: true }];

    // WHEN
    upsertFilter(filters, NEW_FILTER, isNameFilter);

    // THEN
    expect(filters).toEqual([{ name: "name__isnull", value: true }]);
  });
});
