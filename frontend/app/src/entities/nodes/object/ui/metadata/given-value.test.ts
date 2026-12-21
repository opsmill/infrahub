import { describe, expect, it } from "vitest";

import { generateDataLineage, generateNodeCore } from "../../../../../../tests/fake/node";
import { toGivenLineage } from "./given-value";

const netops = generateNodeCore();
const repository = generateNodeCore({
  id: "repository-1",
  display_label: "edge-configuration",
  __typename: "CoreRepository",
});

describe("toGivenLineage", () => {
  it("returns the given owners and sources with their counts", () => {
    // GIVEN
    const owners = { nodes: [netops], deletedIds: [] };
    const sources = { nodes: [repository], deletedIds: [] };
    const lineage = generateDataLineage({
      ownership: { status: "has-owners", origin: { from: "self" }, owners },
      sources,
    });

    // WHEN
    const givenLineage = toGivenLineage(lineage);

    // THEN
    expect(givenLineage).toEqual({
      owners: { status: "set", nodes: owners, count: 1 },
      sources: { status: "set", nodes: sources, count: 1 },
    });
  });

  it("counts the owners and the sources that were deleted", () => {
    // GIVEN
    const owners = { nodes: [netops], deletedIds: ["deleted-owner-1", "deleted-owner-2"] };
    const sources = { nodes: [], deletedIds: ["deleted-source"] };
    const lineage = generateDataLineage({
      ownership: { status: "has-owners", origin: { from: "self" }, owners },
      sources,
    });

    // WHEN
    const givenLineage = toGivenLineage(lineage);

    // THEN
    expect(givenLineage).toEqual({
      owners: { status: "set", nodes: owners, count: 3 },
      sources: { status: "set", nodes: sources, count: 1 },
    });
  });

  it("returns inherited owners when the owners are not set", () => {
    // GIVEN
    const lineage = generateDataLineage({ ownership: { status: "not-set" } });

    // WHEN
    const givenLineage = toGivenLineage(lineage);

    // THEN
    expect(givenLineage?.owners).toEqual({ status: "inherited" });
  });

  it("returns no owner when the owners are set to no owner", () => {
    // GIVEN
    const lineage = generateDataLineage({
      ownership: { status: "no-owner", origin: { from: "self" } },
    });

    // WHEN
    const givenLineage = toGivenLineage(lineage);

    // THEN
    expect(givenLineage?.owners).toEqual({ status: "none" });
  });

  it("returns no source for an empty list of sources", () => {
    // GIVEN
    const lineage = generateDataLineage({ ownership: { status: "not-set" } });

    // WHEN
    const givenLineage = toGivenLineage(lineage);

    // THEN
    expect(givenLineage?.sources).toEqual({ status: "none" });
  });

  it("returns null where owners do not apply", () => {
    // GIVEN
    const lineage = generateDataLineage({
      ownership: null,
      sources: { nodes: [repository], deletedIds: [] },
    });

    // WHEN
    const givenLineage = toGivenLineage(lineage);

    // THEN
    expect(givenLineage).toBeNull();
  });
});
