import { describe, expect, test } from "vitest";

import type {
  DiffLineageMetadataChange,
  DiffPeer,
  DiffTreeFields,
  DiffTreeRelationship,
  LineageMetadataProperty,
} from "@/entities/diff/domain/model/diff-lineage-metadata";

import { generateRelationshipSchema } from "../../../../../tests/fake/schema";
import { buildDiffCardRows } from "./build-diff-card-rows";

function change(lineageMetadataProperty: LineageMetadataProperty): DiffLineageMetadataChange {
  return {
    lineageMetadataProperty,
    previous: { state: "unset" },
    next: {
      state: "items",
      items: [{ id: "id-1", label: "Network Engineering", isDeleted: false }],
    },
    attributePath: null,
    propertyPath: null,
    conflict: null,
  };
}

const empty: DiffTreeFields = {
  attributes: [],
  relationships: [],
  metadata: [],
  fieldMetadata: [],
};
const description = {
  name: "description",
  properties: [],
  metadata: [change("owners")],
  contains_conflict: false,
  conflict: null,
  path_identifier: null,
};
const interfaces: DiffTreeRelationship = {
  name: "interfaces",
  label: "Interfaces",
  cardinality: "MANY",
  elements: [],
  path_identifier: null,
  contains_conflict: false,
};
const peer: DiffPeer = {
  peer_id: "peer",
  peer_label: "Ethernet",
  properties: [],
  metadata: [change("owners")],
  status: "ADDED",
  path_identifier: "peer",
  conflict: null,
  contains_conflict: false,
};
const targetSources = { name: "interfaces", metadata: [change("target_sources")] };

describe("buildDiffCardRows", () => {
  test("groups the lists of the object in one row before the fields", () => {
    // GIVEN
    const node = {
      ...empty,
      attributes: [description],
      metadata: [change("sources"), change("owners")],
    };

    // WHEN
    const rows = buildDiffCardRows({ node, relationshipSchemas: [] });

    // THEN
    expect(rows).toMatchObject([
      {
        kind: "metadata",
        metadata: [{ lineageMetadataProperty: "owners" }, { lineageMetadataProperty: "sources" }],
      },
      { kind: "field", name: "description" },
    ]);
  });

  test("groups direct and target owners on the attribute row", () => {
    // GIVEN
    const node = {
      ...empty,
      attributes: [description],
      fieldMetadata: [{ name: "description", metadata: [change("target_owners")] }],
    };

    // WHEN
    const rows = buildDiffCardRows({ node, relationshipSchemas: [] });

    // THEN
    expect(rows).toMatchObject([
      { kind: "field", name: "description", metadata: [change("owners"), change("target_owners")] },
    ]);
  });

  test("puts the owners of a relationship in its row", () => {
    // GIVEN
    const node = {
      ...empty,
      relationships: [interfaces],
      fieldMetadata: [{ name: "interfaces", metadata: [change("owners")] }],
    };

    // WHEN
    const rows = buildDiffCardRows({ node, relationshipSchemas: [] });

    // THEN
    expect(rows).toMatchObject([
      { kind: "relationship", relationship: interfaces, metadata: [change("owners")] },
    ]);
  });

  test("uses the relationship label when only its sources changed", () => {
    // GIVEN
    const node = {
      ...empty,
      fieldMetadata: [{ name: "interfaces", metadata: [change("sources")] }],
    };
    const relationshipSchemas = [
      generateRelationshipSchema({ name: "interfaces", label: "Interfaces" }),
    ];

    // WHEN
    const rows = buildDiffCardRows({ node, relationshipSchemas });

    // THEN
    expect(rows).toMatchObject([
      { kind: "metadata", name: "interfaces", title: "Interfaces", metadata: [change("sources")] },
    ]);
  });

  test("keeps both discussion paths when grouping metadata", () => {
    // GIVEN
    const sources = {
      ...change("target_sources"),
      attributePath: "attribute",
      propertyPath: "property",
    };
    const node = { ...empty, fieldMetadata: [{ name: "description", metadata: [sources] }] };

    // WHEN
    const rows = buildDiffCardRows({ node, relationshipSchemas: [] });

    // THEN
    expect(rows).toMatchObject([{ kind: "metadata", name: "description", metadata: [sources] }]);
  });

  test("combines peer and field metadata for a single peer", () => {
    // GIVEN
    const relationship: DiffTreeRelationship = {
      ...interfaces,
      cardinality: "ONE",
      elements: [peer],
    };
    const node = { ...empty, relationships: [relationship], fieldMetadata: [targetSources] };

    // WHEN
    const rows = buildDiffCardRows({ node, relationshipSchemas: [] });

    // THEN
    expect(rows).toMatchObject([
      {
        kind: "field",
        title: "Interfaces",
        value: { previous_value: null, new_value: peer.peer_label },
        properties: [],
        metadata: [change("owners"), change("target_sources")],
      },
    ]);
  });

  test("shows a removed single peer only in the previous column", () => {
    // GIVEN
    const relationship: DiffTreeRelationship = {
      ...interfaces,
      cardinality: "ONE",
      elements: [{ ...peer, status: "REMOVED" }],
    };
    const node = { ...empty, relationships: [relationship] };

    // WHEN
    const rows = buildDiffCardRows({ node, relationshipSchemas: [] });

    // THEN
    expect(rows).toMatchObject([
      { kind: "field", value: { previous_value: peer.peer_label, new_value: null } },
    ]);
  });

  test("keeps peer metadata separate from field metadata for multiple peers", () => {
    // GIVEN
    const node = {
      ...empty,
      relationships: [{ ...interfaces, elements: [peer] }],
      fieldMetadata: [targetSources],
    };

    // WHEN
    const rows = buildDiffCardRows({ node, relationshipSchemas: [] });

    // THEN
    expect(rows).toMatchObject([
      {
        kind: "relationship",
        metadata: [change("target_sources")],
        relationship: { elements: [peer] },
      },
    ]);
  });

  test("keeps relationship metadata when the single peer is absent", () => {
    // GIVEN
    const relationship: DiffTreeRelationship = { ...interfaces, cardinality: "ONE" };
    const node = {
      ...empty,
      relationships: [relationship],
      fieldMetadata: [{ name: "interfaces", metadata: [change("owners")] }],
    };

    // WHEN
    const rows = buildDiffCardRows({ node, relationshipSchemas: [] });

    // THEN
    expect(rows).toMatchObject([{ kind: "relationship", metadata: [change("owners")] }]);
  });

  test("falls back to the field name when the schema is missing", () => {
    // GIVEN
    const node = { ...empty, fieldMetadata: [{ name: "unknown", metadata: [change("sources")] }] };

    // WHEN
    const rows = buildDiffCardRows({ node, relationshipSchemas: [] });

    // THEN
    expect(rows).toMatchObject([
      { kind: "metadata", title: "unknown", metadata: [change("sources")] },
    ]);
  });
});
