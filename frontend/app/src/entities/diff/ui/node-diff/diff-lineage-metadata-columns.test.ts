import { describe, expect, test } from "vitest";

import type {
  DiffLineageMetadataItem,
  DiffLineageMetadataValue,
} from "@/entities/diff/domain/model/diff-lineage-metadata";

import {
  buildLineageMetadataColumn,
  buildLineageMetadataColumns,
} from "./diff-lineage-metadata-columns";

const network = { id: "id-1", label: "Network Engineering", isDeleted: false };
const noc = { id: "id-2", label: "NOC on-call", isDeleted: false };
const alice = { id: "id-3", label: "Alice Martin", isDeleted: false };
function items(...items: DiffLineageMetadataItem[]): DiffLineageMetadataValue {
  return { state: "items", items };
}

const cases = [
  { lineageMetadataProperty: "owners", unset: "inherited", empty: "no-owner" },
  { lineageMetadataProperty: "sources", unset: "no-sources", empty: "no-sources" },
  { lineageMetadataProperty: "target_owners", unset: "not-given", empty: "no-owner" },
  { lineageMetadataProperty: "target_sources", unset: "not-given", empty: "no-sources" },
] as const;

describe("buildLineageMetadataColumn", () => {
  test.each(cases)("names unset $lineageMetadataProperty", ({ lineageMetadataProperty, unset }) => {
    // GIVEN
    const value: DiffLineageMetadataValue = { state: "unset" };

    // WHEN
    const result = buildLineageMetadataColumn(lineageMetadataProperty, value);

    // THEN
    expect(result).toEqual({ state: unset });
  });

  test.each(cases)("names empty $lineageMetadataProperty", ({ lineageMetadataProperty, empty }) => {
    // GIVEN
    const value = items();

    // WHEN
    const result = buildLineageMetadataColumn(lineageMetadataProperty, value);

    // THEN
    expect(result).toEqual({ state: empty });
  });

  test("sorts by label with deleted owners last", () => {
    // GIVEN
    const deleted = { id: "deleted", label: "deleted owner", isDeleted: true };
    const value = items(deleted, network, alice);

    // WHEN
    const result = buildLineageMetadataColumn("owners", value);

    // THEN
    expect(result).toEqual({
      state: "items",
      items: [alice, network, deleted].map((item) => ({ ...item, change: null })),
    });
  });
});

describe("buildLineageMetadataColumns", () => {
  test("marks additions and removals only on the branch", () => {
    // GIVEN
    const previous = items(network, noc);
    const next = items(noc, alice);

    // WHEN
    const result = buildLineageMetadataColumns({
      lineageMetadataProperty: "owners",
      previous,
      next,
    });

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
    { name: "named owners", value: items(network) },
    { name: "no owner", value: items() },
    {
      name: "ambiguous labels",
      value: { state: "unmatched-labels" as const, ids: ["a", "b"], labels: "Martin, Alice, NOC" },
    },
  ])("recognizes a template change for $name", ({ value }) => {
    // GIVEN
    const lineageMetadataProperty = "owners";

    // WHEN
    const result = buildLineageMetadataColumns({
      lineageMetadataProperty,
      previous: value,
      next: value,
    });

    // THEN
    expect(result.next).toEqual({ state: "no-longer-copied" });
  });

  test("leaves inherited owners unmarked", () => {
    // GIVEN
    const next = items(network);

    // WHEN
    const result = buildLineageMetadataColumns({
      lineageMetadataProperty: "owners",
      previous: { state: "unset" },
      next,
    });

    // THEN
    expect(result).toEqual({
      previous: { state: "inherited" },
      next: { state: "items", items: [{ ...network, change: null }] },
    });
  });

  test.each(cases)(
    "marks the first addition to $lineageMetadataProperty",
    ({ lineageMetadataProperty, empty }) => {
      // GIVEN
      const previous = items();
      const next = items(alice);

      // WHEN
      const result = buildLineageMetadataColumns({ lineageMetadataProperty, previous, next });

      // THEN
      expect(result).toMatchObject({
        previous: { state: empty },
        next: { items: [{ ...alice, change: "added" }] },
      });
    }
  );

  test.each(cases)(
    "marks the last removal from $lineageMetadataProperty",
    ({ lineageMetadataProperty, empty }) => {
      // GIVEN
      const previous = items(alice);
      const next = items();

      // WHEN
      const result = buildLineageMetadataColumns({ lineageMetadataProperty, previous, next });

      // THEN
      expect(result.next).toMatchObject({
        emptyState: empty,
        items: [{ ...alice, change: "removed" }],
      });
    }
  );

  test.each(["sources", "target_sources", "target_owners"] as const)(
    "does not infer a template change for %s",
    (lineageMetadataProperty) => {
      // GIVEN
      const value = items(alice);

      // WHEN
      const result = buildLineageMetadataColumns({
        lineageMetadataProperty,
        previous: value,
        next: value,
      });

      // THEN
      expect(result.next).toEqual({ state: "items", items: [{ ...alice, change: null }] });
    }
  );
});
