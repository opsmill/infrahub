import { expect, test } from "vitest";

import {
  decodeLineageMetadataValue,
  mapDiffLineageMetadata,
} from "./diff-lineage-metadata.mappers";

test.each([undefined, null, "NULL"])("recognizes %s as unset", (value) => {
  // GIVEN
  const lineageMetadataProperty = "owners";

  // WHEN
  const result = decodeLineageMetadataValue(lineageMetadataProperty, value);

  // THEN
  expect(result).toEqual({ state: "unset" });
});

const invalidValues = ["", "  ", "[broken", "[42]", '[""]', '["id","id"]'];

test.each(invalidValues)("reports malformed metadata without a label for %s", (value) => {
  // GIVEN
  const lineageMetadataProperty = "sources";

  // WHEN
  const result = decodeLineageMetadataValue(lineageMetadataProperty, value);

  // THEN
  expect(result).toEqual({ state: "unavailable", label: null });
});

test.each(invalidValues)("preserves the original label for malformed metadata %s", (value) => {
  // GIVEN
  const label = "Original";

  // WHEN
  const result = decodeLineageMetadataValue("sources", value, label);

  // THEN
  expect(result).toEqual({ state: "unavailable", label });
});

test("keeps missing source labels aligned with their IDs", () => {
  // GIVEN
  const value = ' ["a","b"] ';

  // WHEN
  const result = decodeLineageMetadataValue("target_sources", value);

  // THEN
  expect(result).toEqual({
    state: "items",
    items: [
      { id: "a", label: "deleted source", isDeleted: true },
      { id: "b", label: "deleted source", isDeleted: true },
    ],
  });
});

test("leaves unrelated attributes intact and accepts missing properties", () => {
  // GIVEN
  const names = ["constructor", "__owners", "description__unknown", "foo__bar__sources", "owners"];
  const attributes = names.map((name) => ({
    name,
    properties: null,
    conflict: null,
    contains_conflict: false,
    path_identifier: null,
  }));

  // WHEN
  const result = mapDiffLineageMetadata({ attributes, relationships: [] });

  // THEN
  expect(result.attributes.map((attr) => attr.name)).toEqual(names);
  expect(result.attributes.every((attr) => !attr.properties.length && !attr.metadata.length)).toBe(
    true
  );
  expect(result.metadata).toEqual([]);
  expect(result.fieldMetadata).toEqual([]);
});

test("keeps the separator in the label of a single owner", () => {
  // GIVEN
  const value = '["id-1"]';
  const label = "Martin, Alice";

  // WHEN
  const result = decodeLineageMetadataValue("owners", value, label);

  // THEN
  expect(result).toEqual({
    state: "items",
    items: [{ id: "id-1", label: "Martin, Alice", isDeleted: false }],
  });
});

test("reads a single ID as a list of one source", () => {
  // GIVEN
  const value = "id-1";
  const label = "infrahub-demo-edge";

  // WHEN
  const result = decodeLineageMetadataValue("sources", value, label);

  // THEN
  expect(result).toEqual({
    state: "items",
    items: [{ id: "id-1", label: "infrahub-demo-edge", isDeleted: false }],
  });
});

test("does not guess labels that cannot be matched to the owners", () => {
  // GIVEN
  const value = '["id-1", "id-2"]';
  const label = "Martin, Alice, NOC";

  // WHEN
  const result = decodeLineageMetadataValue("owners", value, label);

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
  const result = decodeLineageMetadataValue("sources", value, null);

  // THEN
  expect(result).toEqual({
    state: "items",
    items: [{ id: "id-1", label: "deleted source", isDeleted: true }],
  });
});

test("matches each ID with the label at its position", () => {
  // GIVEN
  const label = "deleted owner, Network Engineering, Alice Martin";

  // WHEN
  const result = decodeLineageMetadataValue("owners", '["id-1","id-2","id-3"]', label);

  // THEN
  expect(result).toEqual({
    state: "items",
    items: [
      { id: "id-1", label: "deleted owner", isDeleted: true },
      { id: "id-2", label: "Network Engineering", isDeleted: false },
      { id: "id-3", label: "Alice Martin", isDeleted: false },
    ],
  });
});

const sourceAttribute = {
  name: "description__target_sources",
  path_identifier: "attribute",
  conflict: null,
  contains_conflict: false,
};
const sourceProperty = {
  property_type: "HAS_SOURCE",
  previous_value: null,
  new_value: '["id-1"]',
  new_label: "Network Engineering",
  path_identifier: "property",
  last_changed_at: "2026-12-18T00:00:00Z",
  conflict: null,
};

test("keeps both discussion paths when decoding a target source", () => {
  // GIVEN
  const attribute = {
    ...sourceAttribute,
    properties: [{ ...sourceProperty, status: "ADDED" as const }],
  };

  // WHEN
  const result = mapDiffLineageMetadata({ attributes: [attribute], relationships: [] });

  // THEN
  expect(result.fieldMetadata).toMatchObject([
    {
      name: "description",
      metadata: [
        {
          lineageMetadataProperty: "target_sources",
          attributePath: "attribute",
          propertyPath: "property",
          next: { items: [{ id: "id-1" }] },
        },
      ],
    },
  ]);
  expect(result.attributes).toEqual([]);
});

test.each(["node_metadata__sources", "description__target_sources"])(
  "omits unchanged metadata for %s",
  (name) => {
    // GIVEN
    const attribute = {
      ...sourceAttribute,
      name,
      properties: [{ ...sourceProperty, status: "UNCHANGED" as const }],
    };

    // WHEN
    const result = mapDiffLineageMetadata({ attributes: [attribute], relationships: [] });

    // THEN
    expect(result).toEqual({ attributes: [], relationships: [], metadata: [], fieldMetadata: [] });
  }
);
