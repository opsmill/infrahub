import { describe, expect, test } from "vitest";

import { batchSearchResultsByKind } from "@/entities/navigation/domain/rules/batch-search-results-by-kind";

const tag = (index: number) => ({ id: `tag-${index}`, kind: "BuiltinTag" });
const device = (index: number) => ({ id: `device-${index}`, kind: "InfraDevice" });

describe("batchSearchResultsByKind", () => {
  test("pairs each result with the ids of its kind, in the search order", () => {
    // GIVEN
    const results = [tag(1), device(1), tag(2)];

    // WHEN
    const rows = batchSearchResultsByKind(results, 20);

    // THEN
    expect(rows).toEqual([
      { node: tag(1), batchIds: ["tag-1", "tag-2"] },
      { node: device(1), batchIds: ["device-1"] },
      { node: tag(2), batchIds: ["tag-1", "tag-2"] },
    ]);
  });

  test("starts new ids for a kind at each batch of rows", () => {
    // GIVEN
    const results = [tag(1), tag(2), tag(3)];

    // WHEN
    const rows = batchSearchResultsByKind(results, 2);

    // THEN
    expect(rows.map(({ batchIds }) => batchIds)).toEqual([
      ["tag-1", "tag-2"],
      ["tag-1", "tag-2"],
      ["tag-3"],
    ]);
  });

  test("keeps the ids of the rows already listed when more results are added", () => {
    // GIVEN
    const firstResults = [tag(1), device(1)];
    const moreResults = [...firstResults, tag(2), device(2)];

    // WHEN
    const rows = batchSearchResultsByKind(moreResults, 2);

    // THEN
    expect(rows.slice(0, 2)).toEqual(batchSearchResultsByKind(firstResults, 2));
  });

  test("returns no rows when the search has no results", () => {
    // GIVEN
    const results: Array<{ id: string; kind: string }> = [];

    // WHEN
    const rows = batchSearchResultsByKind(results, 20);

    // THEN
    expect(rows).toEqual([]);
  });
});
