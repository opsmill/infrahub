import { expect, test } from "vitest";

import type { MetadataValue } from "../model/diff-metadata";
import { compareMetadataItems } from "./compare-metadata-items";

function items(...ids: string[]): MetadataValue {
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
  const comparison = compareMetadataItems(previous, next);

  // THEN
  expect(comparison).toEqual({ kind: "equal" });
});

test("distinguishes different IDs with the same label", () => {
  // GIVEN
  const previous = items("a");
  const next = items("b");

  // WHEN
  const comparison = compareMetadataItems(previous, next);

  // THEN
  expect(comparison).toMatchObject({
    kind: "changed",
    items: [
      { id: "b", change: "added" },
      { id: "a", change: "removed" },
    ],
  });
});

const incomparable: MetadataValue[] = [
  { state: "unmatched-labels", ids: ["a", "b"], labels: "Doe, Jane, Sam" },
  { state: "unset" },
  { state: "unavailable", label: null },
];

test.each(incomparable)("cannot compare a previous value in state $state", (previous) => {
  // GIVEN
  const next = items("c");

  // WHEN
  const comparison = compareMetadataItems(previous, next);

  // THEN
  expect(comparison).toEqual({ kind: "incomparable" });
});

test.each(incomparable)("cannot compare a next value in state $state", (next) => {
  // GIVEN
  const previous = items("c");

  // WHEN
  const comparison = compareMetadataItems(previous, next);

  // THEN
  expect(comparison).toEqual({ kind: "incomparable" });
});
