import { expect, test } from "vitest";

import type { MetadataValue } from "../model/diff-metadata";
import { compareMetadataItems } from "./compare-metadata-items";

function items(...ids: string[]): MetadataValue {
  return {
    state: "items",
    items: ids.map((id) => ({ id, label: "Same label", isDeleted: false })),
  };
}

test("compares sets by ID even when labels collide or order changes", () => {
  expect(compareMetadataItems(items("a", "b"), items("b", "a"))).toBe("equal");
  expect(compareMetadataItems(items("a"), items("b"))).toMatchObject([
    { id: "b", change: "added" },
    { id: "a", change: "removed" },
  ]);
});

test("does not mark either side when IDs cannot be matched to labels", () => {
  const ambiguous: MetadataValue = {
    state: "unmatched-labels",
    ids: ["a", "b"],
    labels: "Doe, Jane, Sam",
  };
  for (const other of [
    ambiguous,
    { state: "unset" },
    { state: "unavailable", label: null },
  ] as const) {
    expect(compareMetadataItems(other, items("c"))).toBeNull();
    expect(compareMetadataItems(items("c"), other)).toBeNull();
  }
});
