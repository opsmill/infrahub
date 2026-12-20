import { expect, test } from "vitest";

import { decodeMetadataValue, mapDiffMetadata } from "./diff-metadata.mappers";

test.each([undefined, null, "NULL"])("recognizes %s as unset", (value) => {
  expect(decodeMetadataValue("owners", value)).toEqual({ state: "unset" });
});

test.each(["", "  ", "[broken", "[42]", '[""]', '["id","id"]'])(
  "keeps a safe fallback for invalid input %s",
  (value) => {
    expect(decodeMetadataValue("sources", value)).toEqual({ state: "unavailable", label: null });
    expect(decodeMetadataValue("sources", value, "Original")).toEqual({
      state: "unavailable",
      label: "Original",
    });
  }
);

test("keeps missing source labels aligned with their IDs", () => {
  expect(decodeMetadataValue("target_sources", ' ["a","b"] ')).toEqual({
    state: "items",
    items: [
      { id: "a", label: "deleted source", isDeleted: true },
      { id: "b", label: "deleted source", isDeleted: true },
    ],
  });
});

test("leaves unrelated attributes intact and accepts missing properties", () => {
  const names = ["constructor", "__owners", "description__unknown", "foo__bar__sources", "owners"];
  const attributes = names.map((name) => ({
    name,
    properties: null,
    conflict: null,
    contains_conflict: false,
    path_identifier: null,
  }));
  const result = mapDiffMetadata({ attributes, relationships: [] });
  expect(result.attributes.map((attr) => attr.name)).toEqual(names);
  expect(result.attributes.every((attr) => !attr.properties.length && !attr.metadata.length)).toBe(
    true
  );
  expect(result.metadata).toEqual([]);
  expect(result.fieldMetadata).toEqual([]);
});
