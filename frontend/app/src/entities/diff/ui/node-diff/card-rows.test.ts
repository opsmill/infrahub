import { describe, expect, test } from "vitest";

import type {
  DiffAttribute,
  DiffProperty,
  DiffRelationship,
} from "@/entities/diff/ui/node-diff/types";

import { generateRelationshipSchema } from "../../../../../tests/fake/schema";
import { diffCardRows } from "./card-rows";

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
    expect(rows.map(({ shows }) => shows)).toEqual(["object-metadata", "attribute"]);
    expect(rows[0]).toMatchObject({
      shows: "object-metadata",
      lists: [{ list: "owners" }, { list: "sources" }],
    });
  });

  test("puts the owners given to an attribute in the row of that attribute", () => {
    // GIVEN
    const attributes = [attribute("description"), attribute("description__target_owners")];

    // WHEN
    const rows = diffCardRows({ node: { attributes, relationships: [] }, relationshipSchemas: [] });

    // THEN
    expect(rows).toEqual([
      {
        shows: "attribute",
        attribute: attributes[0],
        fieldLists: [{ list: "given_owners", property: ownersProperty }],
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
    expect(rows).toEqual([
      {
        shows: "relationship",
        relationship: interfaces,
        fieldLists: [{ list: "owners", property: ownersProperty }],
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
        shows: "field-lists",
        field: "interfaces",
        title: "Interfaces",
        lists: [{ list: "sources" }],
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
