import { describe, expect, test } from "vitest";

import { decodeMetadataValue } from "@/entities/diff/api/diff-metadata.mappers";
import type { MetadataListKind } from "@/entities/diff/domain/model/diff-metadata";

import { buildMetadataColumn, buildMetadataColumns, type MetadataColumn } from "./metadata-columns";

type Input = { value: string | null; label?: string | null };
function listColumn({ list, value, label }: Input & { list: MetadataListKind }) {
  return buildMetadataColumn(list, decodeMetadataValue(list, value, label));
}
function listColumns({
  list,
  previous,
  next,
}: {
  list: MetadataListKind;
  previous: Input;
  next: Input;
}) {
  return buildMetadataColumns({
    kind: list,
    previous: decodeMetadataValue(list, previous.value, previous.label),
    next: decodeMetadataValue(list, next.value, next.label),
  });
}

const UNSET_COLUMNS: Array<[MetadataListKind, MetadataColumn]> = [
  ["owners", { state: "inherited" }],
  ["sources", { state: "no-sources" }],
  ["target_owners", { state: "not-given" }],
  ["target_sources", { state: "not-given" }],
];

const EMPTY_COLUMNS: Array<[MetadataListKind, MetadataColumn]> = [
  ["owners", { state: "no-owner" }],
  ["sources", { state: "no-sources" }],
  ["target_owners", { state: "no-owner" }],
  ["target_sources", { state: "no-sources" }],
];

describe("listColumn", () => {
  test.each(UNSET_COLUMNS)("names a list of %s that is not set", (list, column) => {
    // GIVEN
    const value = null;

    // WHEN
    const result = listColumn({ list, value });

    // THEN
    expect(result).toEqual(column);
  });

  test.each(EMPTY_COLUMNS)("names an empty list of %s", (list, column) => {
    // GIVEN
    const value = "[]";

    // WHEN
    const result = listColumn({ list, value });

    // THEN
    expect(result).toEqual(column);
  });

  test("gives each owner the label at its position, deleted owners last", () => {
    // GIVEN
    const value = '["id-1", "id-2", "id-3"]';
    const label = "deleted owner, Network Engineering, Alice Martin";

    // WHEN
    const result = listColumn({ list: "owners", value, label });

    // THEN
    expect(result).toEqual({
      state: "items",
      items: [
        { id: "id-3", label: "Alice Martin", isDeleted: false, change: null },
        { id: "id-2", label: "Network Engineering", isDeleted: false, change: null },
        { id: "id-1", label: "deleted owner", isDeleted: true, change: null },
      ],
    });
  });

  test("keeps the separator in the label of a single owner", () => {
    // GIVEN
    const value = '["id-1"]';
    const label = "Martin, Alice";

    // WHEN
    const result = listColumn({ list: "owners", value, label });

    // THEN
    expect(result).toEqual({
      state: "items",
      items: [{ id: "id-1", label: "Martin, Alice", isDeleted: false, change: null }],
    });
  });

  test("reads a single ID as a list of one source", () => {
    // GIVEN
    const value = "id-1";
    const label = "infrahub-demo-edge";

    // WHEN
    const result = listColumn({ list: "sources", value, label });

    // THEN
    expect(result).toEqual({
      state: "items",
      items: [{ id: "id-1", label: "infrahub-demo-edge", isDeleted: false, change: null }],
    });
  });

  test("does not guess labels that cannot be matched to the owners", () => {
    // GIVEN
    const value = '["id-1", "id-2"]';
    const label = "Martin, Alice, NOC";

    // WHEN
    const result = listColumn({ list: "owners", value, label });

    // THEN
    expect(result).toEqual({
      state: "unmatched-labels",
      ids: ["id-1", "id-2"],
      labels: "Martin, Alice, NOC",
    });
  });

  test("shows a source without a label as deleted", () => {
    // GIVEN
    const value = "id-1";

    // WHEN
    const result = listColumn({ list: "sources", value, label: null });

    // THEN
    expect(result).toEqual({
      state: "items",
      items: [{ id: "id-1", label: "deleted source", isDeleted: true, change: null }],
    });
  });
});

describe("listColumns", () => {
  test("marks in the branch column the owners that the branch added and removed", () => {
    // GIVEN
    const previous = { value: '["id-1", "id-2"]', label: "Network Engineering, NOC on-call" };
    const next = { value: '["id-2", "id-3"]', label: "NOC on-call, Alice Martin" };

    // WHEN
    const result = listColumns({ list: "owners", previous, next });

    // THEN
    expect(result.previous).toEqual({
      state: "items",
      items: [
        { id: "id-1", label: "Network Engineering", isDeleted: false, change: null },
        { id: "id-2", label: "NOC on-call", isDeleted: false, change: null },
      ],
    });
    expect(result.next).toEqual({
      state: "items",
      items: [
        { id: "id-3", label: "Alice Martin", isDeleted: false, change: "added" },
        { id: "id-1", label: "Network Engineering", isDeleted: false, change: "removed" },
        { id: "id-2", label: "NOC on-call", isDeleted: false, change: null },
      ],
    });
  });

  test.each([
    ["owners", '["id-1"]', "Network Engineering"],
    ["no owner", "[]", null],
    ["labels that cannot be matched", '["id-1", "id-2"]', "Martin, Alice, NOC"],
  ])("tells that a list kept its %s but is no longer a copy of the template", (_, value, label) => {
    // GIVEN
    const end = { value, label };

    // WHEN
    const result = listColumns({ list: "owners", previous: end, next: end });

    // THEN
    expect(result.next).toEqual({ state: "no-longer-copied" });
  });

  test("marks nothing when one end is not a list", () => {
    // GIVEN
    const previous = { value: null };
    const next = { value: '["id-1"]', label: "Network Engineering" };

    // WHEN
    const result = listColumns({ list: "owners", previous, next });

    // THEN
    expect(result).toEqual({
      previous: { state: "inherited" },
      next: {
        state: "items",
        items: [{ id: "id-1", label: "Network Engineering", isDeleted: false, change: null }],
      },
    });
  });
});

test.each(["owners", "sources", "target_owners", "target_sources"] as const)(
  "marks first additions and last removals for %s",
  (list) => {
    const empty = { value: "[]" };
    const item = { value: '["id"]', label: "Alice" };
    const state = list.endsWith("sources") ? "no-sources" : "no-owner";
    expect(listColumns({ list, previous: empty, next: item })).toMatchObject({
      previous: { state },
      next: { items: [{ change: "added", label: "Alice" }] },
    });
    expect(listColumns({ list, previous: item, next: empty }).next).toMatchObject({
      emptyState: state,
      items: [{ change: "removed", label: "Alice" }],
    });
  }
);

test.each(["sources", "target_sources", "target_owners"] as const)(
  "does not infer a template change for %s",
  (list) => {
    const end = { value: "id", label: "Alice" };
    expect(listColumns({ list, previous: end, next: end }).next).toMatchObject({
      state: "items",
      items: [{ change: null }],
    });
  }
);
