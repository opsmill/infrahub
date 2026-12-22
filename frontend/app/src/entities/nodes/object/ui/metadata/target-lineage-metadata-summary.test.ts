import { describe, expect, it } from "vitest";

import { generateLineageMetadata, generateNodeCore } from "../../../../../../tests/fake/node";
import { toTargetLineageMetadataSummary } from "./target-lineage-metadata-summary";

const netops = generateNodeCore();
const repository = generateNodeCore({
  id: "repository-1",
  display_label: "edge-configuration",
  __typename: "CoreRepository",
});

describe("toTargetLineageMetadataSummary", () => {
  it("returns the given owners and sources with their counts", () => {
    // GIVEN
    const owners = { nodes: [netops], deletedIds: [] };
    const sources = { nodes: [repository], deletedIds: [] };
    const lineage = generateLineageMetadata({
      ownership: { status: "has-owners", origin: { from: "self" }, owners },
      sources,
    });

    // WHEN
    const targetLineageMetadataSummary = toTargetLineageMetadataSummary(lineage);

    // THEN
    expect(targetLineageMetadataSummary).toEqual({
      owners: { status: "set", nodes: owners, count: 1 },
      sources: { status: "set", nodes: sources, count: 1 },
    });
  });

  it("counts the owners and the sources that were deleted", () => {
    // GIVEN
    const owners = { nodes: [netops], deletedIds: ["deleted-owner-1", "deleted-owner-2"] };
    const sources = { nodes: [], deletedIds: ["deleted-source"] };
    const lineage = generateLineageMetadata({
      ownership: { status: "has-owners", origin: { from: "self" }, owners },
      sources,
    });

    // WHEN
    const targetLineageMetadataSummary = toTargetLineageMetadataSummary(lineage);

    // THEN
    expect(targetLineageMetadataSummary).toEqual({
      owners: { status: "set", nodes: owners, count: 3 },
      sources: { status: "set", nodes: sources, count: 1 },
    });
  });

  it("returns inherited owners when the owners are not set", () => {
    // GIVEN
    const lineage = generateLineageMetadata({ ownership: { status: "not-set" } });

    // WHEN
    const targetLineageMetadataSummary = toTargetLineageMetadataSummary(lineage);

    // THEN
    expect(targetLineageMetadataSummary?.owners).toEqual({ status: "inherited" });
  });

  it("returns no owner when the owners are set to no owner", () => {
    // GIVEN
    const lineage = generateLineageMetadata({
      ownership: { status: "no-owner", origin: { from: "self" } },
    });

    // WHEN
    const targetLineageMetadataSummary = toTargetLineageMetadataSummary(lineage);

    // THEN
    expect(targetLineageMetadataSummary?.owners).toEqual({ status: "none" });
  });

  it("returns no source for an empty list of sources", () => {
    // GIVEN
    const lineage = generateLineageMetadata({ ownership: { status: "not-set" } });

    // WHEN
    const targetLineageMetadataSummary = toTargetLineageMetadataSummary(lineage);

    // THEN
    expect(targetLineageMetadataSummary?.sources).toEqual({ status: "none" });
  });

  it("returns null where owners do not apply", () => {
    // GIVEN
    const lineage = generateLineageMetadata({
      ownership: null,
      sources: { nodes: [repository], deletedIds: [] },
    });

    // WHEN
    const targetLineageMetadataSummary = toTargetLineageMetadataSummary(lineage);

    // THEN
    expect(targetLineageMetadataSummary).toBeNull();
  });
});
