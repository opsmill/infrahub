import { describe, expect, test } from "vitest";

import { listColumn, listColumns, ownerListPlaceOf } from "./owner-list";

describe("ownerListPlaceOf", () => {
  test.each([
    ["node_metadata__owners", { on: "object", list: "owners" }],
    ["node_metadata__sources", { on: "object", list: "sources" }],
    ["node_metadata__target_owners", { on: "object", list: "given_owners" }],
    ["interfaces__owners", { on: "field", field: "interfaces", list: "owners" }],
    ["interfaces__sources", { on: "field", field: "interfaces", list: "sources" }],
    ["description__target_owners", { on: "field", field: "description", list: "given_owners" }],
  ])("places the list of %s", (fieldName, place) => {
    // WHEN
    const result = ownerListPlaceOf(fieldName);

    // THEN
    expect(result).toEqual(place);
  });

  test.each(["description", "target_owners", "__owners", "constructor"])(
    "keeps %s as a regular field",
    (fieldName) => {
      // WHEN
      const result = ownerListPlaceOf(fieldName);

      // THEN
      expect(result).toBeNull();
    }
  );
});

describe("listColumn", () => {
  test.each([
    ["owners", { state: "inherited" }],
    ["sources", { state: "no-sources" }],
    ["given_owners", { state: "not-given" }],
  ] as const)("names a list of %s that is not set", (list, column) => {
    // WHEN
    const result = listColumn({ list, value: null });

    // THEN
    expect(result).toEqual(column);
  });

  test.each([
    ["owners", { state: "no-owner" }],
    ["sources", { state: "no-sources" }],
    ["given_owners", { state: "no-owner" }],
  ] as const)("names an empty list of %s", (list, column) => {
    // WHEN
    const result = listColumn({ list, value: "[]" });

    // THEN
    expect(result).toEqual(column);
  });

  test("gives each item the label at its position, deleted items last", () => {
    // WHEN
    const result = listColumn({
      list: "owners",
      value: '["id-1", "id-2", "id-3"]',
      label: "deleted owner, Network Engineering, Alice Martin",
    });

    // THEN
    expect(result).toEqual({
      state: "items",
      items: [
        { id: "id-3", label: "Alice Martin", isDeleted: false, change: null },
        { id: "id-2", label: "Network Engineering", isDeleted: false, change: null },
        { id: "id-1", label: "deleted owner", isDeleted: true, change: null },
      ],
    });
  });

  test("keeps the separator in the label of a single item", () => {
    // WHEN
    const result = listColumn({ list: "owners", value: '["id-1"]', label: "Martin, Alice" });

    // THEN
    expect(result).toEqual({
      state: "items",
      items: [{ id: "id-1", label: "Martin, Alice", isDeleted: false, change: null }],
    });
  });

  test("reads a single ID as a list of one item", () => {
    // WHEN
    const result = listColumn({ list: "sources", value: "id-1", label: "infrahub-demo-edge" });

    // THEN
    expect(result).toEqual({
      state: "items",
      items: [{ id: "id-1", label: "infrahub-demo-edge", isDeleted: false, change: null }],
    });
  });

  test("does not guess labels that cannot be matched to the items", () => {
    // WHEN
    const result = listColumn({
      list: "owners",
      value: '["id-1", "id-2"]',
      label: "Martin, Alice, NOC",
    });

    // THEN
    expect(result).toEqual({ state: "unmatched-labels", labels: "Martin, Alice, NOC" });
  });

  test("shows an item without a label as deleted", () => {
    // WHEN
    const result = listColumn({ list: "sources", value: "id-1", label: null });

    // THEN
    expect(result).toEqual({
      state: "items",
      items: [{ id: "id-1", label: "deleted source", isDeleted: true, change: null }],
    });
  });
});

describe("listColumns", () => {
  test("marks in the branch column the items that the branch added and removed", () => {
    // WHEN
    const result = listColumns({
      list: "owners",
      previous: { value: '["id-1", "id-2"]', label: "Network Engineering, NOC on-call" },
      next: { value: '["id-2", "id-3"]', label: "NOC on-call, Alice Martin" },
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

  test("tells that a list kept its items but is no longer a copy of the template", () => {
    // WHEN
    const result = listColumns({
      list: "owners",
      previous: { value: '["id-1"]', label: "Network Engineering" },
      next: { value: '["id-1"]', label: "Network Engineering" },
    });

    // THEN
    expect(result.next).toEqual({ state: "no-longer-copied", list: "owners" });
  });

  test.each([
    ["no owner", "[]", null],
    ["labels that cannot be matched", '["id-1", "id-2"]', "Martin, Alice, NOC"],
  ])("tells that a list kept %s but is no longer a copy of the template", (_, value, label) => {
    // WHEN
    const result = listColumns({
      list: "owners",
      previous: { value, label },
      next: { value, label },
    });

    // THEN
    expect(result.next).toEqual({ state: "no-longer-copied", list: "owners" });
  });

  test("marks nothing when one column is not a list", () => {
    // WHEN
    const result = listColumns({
      list: "owners",
      previous: { value: null },
      next: { value: '["id-1"]', label: "Network Engineering" },
    });

    // THEN
    expect(result).toEqual({
      previous: { state: "inherited" },
      next: {
        state: "items",
        items: [{ id: "id-1", label: "Network Engineering", isDeleted: false, change: null }],
      },
    });
  });
});
