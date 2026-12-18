import { describe, expect, test } from "vitest";

import {
  branchListItems,
  hasSameItems,
  metadataListEnd,
  metadataListPlaceOf,
} from "./metadata-list";

describe("metadataListPlaceOf", () => {
  test.each([
    ["node_metadata__owners", { on: "object", list: "owners" }],
    ["node_metadata__sources", { on: "object", list: "sources" }],
    ["node_metadata__target_owners", { on: "object", list: "given_owners" }],
    ["interfaces__owners", { on: "field", field: "interfaces", list: "owners" }],
    ["interfaces__sources", { on: "field", field: "interfaces", list: "sources" }],
    ["description__target_owners", { on: "field", field: "description", list: "given_owners" }],
  ])("places the list of %s", (fieldName, place) => {
    // WHEN
    const result = metadataListPlaceOf(fieldName);

    // THEN
    expect(result).toEqual(place);
  });

  test.each(["description", "target_owners", "__owners", "constructor"])(
    "keeps %s as a regular field",
    (fieldName) => {
      // WHEN
      const result = metadataListPlaceOf(fieldName);

      // THEN
      expect(result).toBeNull();
    }
  );
});

describe("metadataListEnd", () => {
  test.each([null, undefined, "NULL"])("reads %s as a list that is not set", (value) => {
    // WHEN
    const end = metadataListEnd({ value, label: null });

    // THEN
    expect(end).toEqual({ state: "unset" });
  });

  test("reads an empty list as no owner", () => {
    // WHEN
    const end = metadataListEnd({ value: "[]", label: null });

    // THEN
    expect(end).toEqual({ state: "empty" });
  });

  test("gives each item the label at its position", () => {
    // WHEN
    const end = metadataListEnd({
      value: '["id-1", "id-2"]',
      label: "Network Engineering, deleted owner",
    });

    // THEN
    expect(end).toEqual({
      state: "items",
      items: [
        { id: "id-1", label: "Network Engineering" },
        { id: "id-2", label: "deleted owner" },
      ],
    });
  });

  test("keeps the separator in the label of a single item", () => {
    // WHEN
    const end = metadataListEnd({ value: '["id-1"]', label: "Martin, Alice" });

    // THEN
    expect(end).toEqual({ state: "items", items: [{ id: "id-1", label: "Martin, Alice" }] });
  });

  test("reads a single ID as a list of one item", () => {
    // WHEN
    const end = metadataListEnd({ value: "id-1", label: "Network Engineering" });

    // THEN
    expect(end).toEqual({ state: "items", items: [{ id: "id-1", label: "Network Engineering" }] });
  });

  test("does not guess labels that cannot be matched to the items", () => {
    // WHEN
    const end = metadataListEnd({ value: '["id-1", "id-2"]', label: "Martin, Alice, NOC" });

    // THEN
    expect(end).toEqual({
      state: "unmatched-labels",
      ids: ["id-1", "id-2"],
      labels: "Martin, Alice, NOC",
    });
  });

  test("keeps the items of a list that has no label", () => {
    // WHEN
    const end = metadataListEnd({ value: '["id-1"]', label: null });

    // THEN
    expect(end).toEqual({ state: "items", items: [{ id: "id-1", label: null }] });
  });
});

describe("branchListItems", () => {
  const NET_ENG = { id: "id-1", label: "Network Engineering" };
  const NOC = { id: "id-2", label: "NOC on-call" };
  const ALICE = { id: "id-3", label: "Alice Martin" };

  test("marks the items that the branch added and removed, sorted by label", () => {
    // WHEN
    const items = branchListItems({ previous: [NET_ENG, NOC], next: [NOC, ALICE] });

    // THEN
    expect(items).toEqual([
      { ...ALICE, change: "added" },
      { ...NET_ENG, change: "removed" },
      { ...NOC, change: null },
    ]);
  });

  test("puts the items without a label last", () => {
    // WHEN
    const items = branchListItems({
      previous: [],
      next: [{ id: "id-4", label: null }, NOC],
    });

    // THEN
    expect(items.map(({ id }) => id)).toEqual(["id-2", "id-4"]);
  });
});

describe("hasSameItems", () => {
  test("tells that a list kept its items in any order", () => {
    // GIVEN
    const previous = metadataListEnd({ value: '["id-1", "id-2"]', label: "A, B" });
    const next = metadataListEnd({ value: '["id-2", "id-1"]', label: "B, A" });

    // WHEN
    const result = hasSameItems({ previous, next });

    // THEN
    expect(result).toBe(true);
  });

  test("tells that a list changed its items", () => {
    // GIVEN
    const previous = metadataListEnd({ value: '["id-1"]', label: "A" });
    const next = metadataListEnd({ value: '["id-2"]', label: "B" });

    // WHEN
    const result = hasSameItems({ previous, next });

    // THEN
    expect(result).toBe(false);
  });

  test("never matches a list with a list that is not set", () => {
    // GIVEN
    const previous = metadataListEnd({ value: null });
    const next = metadataListEnd({ value: null });

    // WHEN
    const result = hasSameItems({ previous, next });

    // THEN
    expect(result).toBe(false);
  });
});
