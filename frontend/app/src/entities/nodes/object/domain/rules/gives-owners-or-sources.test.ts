import { describe, expect, it } from "vitest";

import type { DataLineage } from "@/entities/nodes/object/domain/model/node-metadata";

import { generateDataLineage } from "../../../../../../tests/fake/node";
import { givesOwnersOrSources } from "./gives-owners-or-sources";

const netops = { id: "group-netops", display_label: "NetOps", __typename: "CoreAccountGroup" };

const cases: Array<{ name: string; lineage: DataLineage; expected: boolean }> = [
  {
    name: "owners",
    lineage: generateDataLineage({
      ownership: {
        status: "has-owners",
        origin: { from: "self" },
        owners: { nodes: [netops], deletedIds: [] },
      },
    }),
    expected: true,
  },
  {
    name: "only owners that were deleted",
    lineage: generateDataLineage({
      ownership: {
        status: "has-owners",
        origin: { from: "self" },
        owners: { nodes: [], deletedIds: ["deleted-node"] },
      },
    }),
    expected: true,
  },
  {
    name: "no owner",
    lineage: generateDataLineage({ ownership: { status: "no-owner", origin: { from: "self" } } }),
    expected: true,
  },
  {
    name: "a source",
    lineage: generateDataLineage({
      ownership: { status: "not-set" },
      sources: { nodes: [netops], deletedIds: [] },
    }),
    expected: true,
  },
  {
    name: "only a source that was deleted",
    lineage: generateDataLineage({
      ownership: { status: "not-set" },
      sources: { nodes: [], deletedIds: ["deleted-node"] },
    }),
    expected: true,
  },
  {
    name: "neither owners nor sources",
    lineage: generateDataLineage({ ownership: { status: "not-set" } }),
    expected: false,
  },
  {
    name: "nothing where owners do not apply",
    lineage: generateDataLineage({ ownership: null }),
    expected: false,
  },
];

describe("givesOwnersOrSources", () => {
  it.each(cases)("returns $expected for a lineage that gives $name", ({ lineage, expected }) => {
    // GIVEN
    const givenLineage = lineage;

    // WHEN
    const result = givesOwnersOrSources(givenLineage);

    // THEN
    expect(result).toBe(expected);
  });
});
