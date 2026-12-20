import { describe, expect, test } from "vitest";

import { mapDiffMetadata } from "@/entities/diff/api/diff-metadata.mappers";
import type {
  DiffAttribute,
  DiffProperty,
  DiffRelationship,
} from "@/entities/diff/domain/model/diff-node";

import { generateRelationshipSchema } from "../../../../../tests/fake/schema";
import { buildDiffCardRows } from "./build-diff-card-rows";

function diffCardRows({
  node,
  relationshipSchemas,
}: {
  node: Parameters<typeof mapDiffMetadata>[0];
  relationshipSchemas: Parameters<typeof buildDiffCardRows>[0]["relationshipSchemas"];
}) {
  return buildDiffCardRows({ node: mapDiffMetadata(node), relationshipSchemas });
}

const ownersProperty: DiffProperty = {
  property_type: "HAS_OWNER",
  previous_value: null,
  new_value: '["id-1"]',
  new_label: "Network Engineering",
  status: "ADDED",
  conflict: null,
  path_identifier: "",
  last_changed_at: "2026-12-18T00:00:00Z",
};

const attribute = (name: string, properties: DiffProperty[] = [ownersProperty]): DiffAttribute => ({
  uuid: `${name}-uuid`,
  name,
  properties,
  contains_conflict: false,
  conflict: null,
  path_identifier: "",
});

const interfaces: DiffRelationship = {
  uuid: "interfaces-uuid",
  name: "interfaces",
  label: "Interfaces",
  cardinality: "MANY",
  elements: [],
  path_identifier: "",
  contains_conflict: false,
};

describe("diffCardRows", () => {
  test("groups the lists of the object in one row before the fields", () => {
    // GIVEN
    const attributes = [
      attribute("description"),
      attribute("node_metadata__sources", [{ ...ownersProperty, property_type: "HAS_SOURCE" }]),
      attribute("node_metadata__owners"),
    ];

    // WHEN
    const rows = diffCardRows({ node: { attributes, relationships: [] }, relationshipSchemas: [] });

    // THEN
    expect(rows.map(({ kind }) => kind)).toEqual(["metadata", "field"]);
    expect(rows[0]).toMatchObject({
      kind: "metadata",
      metadata: [{ kind: "owners" }, { kind: "sources" }],
    });
  });

  test("puts the owners given to an attribute in the row of that attribute", () => {
    // GIVEN
    const attributes = [attribute("description"), attribute("description__target_owners")];

    // WHEN
    const rows = diffCardRows({ node: { attributes, relationships: [] }, relationshipSchemas: [] });

    // THEN
    expect(rows).toMatchObject([
      {
        kind: "field",
        name: "description",
        metadata: [
          { kind: "owners" },
          { kind: "target_owners", next: { items: [{ id: "id-1" }] } },
        ],
      },
    ]);
  });

  test("puts the owners of a relationship in the row of that relationship", () => {
    // GIVEN
    const attributes = [attribute("interfaces__owners")];

    // WHEN
    const rows = diffCardRows({
      node: { attributes, relationships: [interfaces] },
      relationshipSchemas: [],
    });

    // THEN
    expect(rows).toMatchObject([
      {
        kind: "relationship",
        relationship: interfaces,
        metadata: [{ kind: "owners", next: { items: [{ id: "id-1" }] } }],
      },
    ]);
  });

  test("titles the lists of a relationship without other changes with the relationship label", () => {
    // GIVEN
    const attributes = [
      attribute("interfaces__sources", [{ ...ownersProperty, property_type: "HAS_SOURCE" }]),
    ];
    const relationshipSchemas = [
      generateRelationshipSchema({ name: "interfaces", label: "Interfaces" }),
    ];

    // WHEN
    const rows = diffCardRows({ node: { attributes, relationships: [] }, relationshipSchemas });

    // THEN
    expect(rows).toMatchObject([
      {
        kind: "metadata",
        name: "interfaces",
        title: "Interfaces",
        metadata: [{ kind: "sources" }],
      },
    ]);
  });

  test("leaves out a list that did not change", () => {
    // GIVEN
    const attributes = [
      attribute("node_metadata__owners", [{ ...ownersProperty, status: "UNCHANGED" }]),
    ];

    // WHEN
    const rows = diffCardRows({ node: { attributes, relationships: [] }, relationshipSchemas: [] });

    // THEN
    expect(rows).toEqual([]);
  });
});

test("keeps the original paths for both discussions on a grouped list", () => {
  const attributes = [
    {
      ...attribute("description__target_sources", [
        { ...ownersProperty, property_type: "HAS_SOURCE", path_identifier: "property" },
      ]),
      path_identifier: "attribute",
    },
  ];
  expect(
    diffCardRows({ node: { attributes, relationships: [] }, relationshipSchemas: [] })
  ).toMatchObject([
    {
      kind: "metadata",
      name: "description",
      metadata: [{ kind: "target_sources", attributePath: "attribute", propertyPath: "property" }],
    },
  ]);
});

test.each(["ONE", "MANY"] as const)(
  "groups field changes and separates peer metadata with cardinality %s",
  (cardinality) => {
    const element = {
      peer_id: "peer",
      peer_label: "Ethernet",
      properties: [ownersProperty],
      status: "ADDED" as const,
      path_identifier: "peer",
      conflict: null,
      contains_conflict: false,
    };
    const relationship = { ...interfaces, cardinality, elements: [element] };
    const rows = diffCardRows({
      node: {
        attributes: [
          attribute("interfaces__target_sources", [
            { ...ownersProperty, property_type: "HAS_SOURCE" },
          ]),
        ],
        relationships: [relationship],
      },
      relationshipSchemas: [],
    });
    if (cardinality === "ONE") {
      expect(rows).toMatchObject([
        {
          kind: "field",
          title: "Interfaces",
          properties: [],
          metadata: [{ kind: "owners" }, { kind: "target_sources" }],
        },
      ]);
    } else {
      expect(rows).toMatchObject([
        {
          kind: "relationship",
          metadata: [{ kind: "target_sources" }],
          relationship: { elements: [{ properties: [], metadata: [{ kind: "owners" }] }] },
        },
      ]);
    }
  }
);

test("handles a single relationship without a peer and unknown field metadata", () => {
  const rows = diffCardRows({
    node: {
      attributes: [attribute("unknown__sources"), attribute("interfaces__owners")],
      relationships: [{ ...interfaces, cardinality: "ONE" }],
    },
    relationshipSchemas: [],
  });
  expect(rows).toMatchObject([
    { kind: "metadata", title: "unknown" },
    { kind: "relationship", metadata: [{ kind: "owners" }] },
  ]);
});
