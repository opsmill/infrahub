import { expect, test } from "vitest";

import type { DiffLineageMetadataValue } from "../model/diff-lineage-metadata";
import { compareLineageMetadataItems } from "./compare-lineage-metadata-items";

function items(...ids: string[]): DiffLineageMetadataValue {
  return {
    state: "items",
    items: ids.map((id) => ({ id, label: "Same label", isDeleted: false })),
  };
}

test("ignores item order when IDs match", () => {
  // GIVEN
  const previous = items("a", "b");
  const next = items("b", "a");

  // WHEN
  const comparison = compareLineageMetadataItems(previous, next);

  // THEN
  expect(comparison).toEqual({ kind: "equal" });
});

test("distinguishes different IDs with the same label", () => {
  // GIVEN
  const previous = items("a");
  const next = items("b");

  // WHEN
  const comparison = compareLineageMetadataItems(previous, next);

  // THEN
  expect(comparison).toMatchObject({
    kind: "changed",
    items: [
      { id: "b", change: "added" },
      { id: "a", change: "removed" },
    ],
  });
});

const incomparable: DiffLineageMetadataValue[] = [
  { state: "unmatched-labels", ids: ["a", "b"], labels: "Doe, Jane, Sam" },
  { state: "unset" },
  { state: "unavailable", label: null },
];

test.each(incomparable)("cannot compare a previous value in state $state", (previous) => {
  // GIVEN
  const next = items("c");

  // WHEN
  const comparison = compareLineageMetadataItems(previous, next);

  // THEN
  expect(comparison).toEqual({ kind: "incomparable" });
});

test.each(incomparable)("cannot compare a next value in state $state", (next) => {
  // GIVEN
  const previous = items("c");

  // WHEN
  const comparison = compareLineageMetadataItems(previous, next);

  // THEN
  expect(comparison).toEqual({ kind: "incomparable" });
});
