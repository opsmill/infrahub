import { describe, expect, it } from "vitest";

import { parseFilterNode } from "@/entities/nodes/filters/domain/rules/parse-filter-node";

describe("parseFilterNode", () => {
  it("keeps the id and the label of a node, and drops its other fields", () => {
    // GIVEN
    const value = { id: "group-1", display_label: "Network team", __typename: "CoreAccountGroup" };

    // WHEN
    const result = parseFilterNode(value);

    // THEN
    expect(result).toEqual({ id: "group-1", display_label: "Network team" });
  });

  it.each([
    { case: "is missing", value: { id: "group-1" } },
    { case: "is null", value: { id: "group-1", display_label: null } },
    { case: "is empty", value: { id: "group-1", display_label: "" } },
  ])("uses the id as the label when the label $case", ({ value }) => {
    // GIVEN
    const node = value;

    // WHEN
    const result = parseFilterNode(node);

    // THEN
    expect(result).toEqual({ id: "group-1", display_label: "group-1" });
  });

  it.each([
    { case: "undefined", value: undefined },
    { case: "null", value: null },
    { case: "a string", value: "group-1" },
    { case: "a list of nodes", value: [{ id: "group-1", display_label: "Network team" }] },
    { case: "an object without an id", value: { display_label: "Network team" } },
    { case: "an object with an empty id", value: { id: "", display_label: "Network team" } },
    { case: "an object with a number as id", value: { id: 12, display_label: "Network team" } },
    { case: "an object with a number as label", value: { id: "group-1", display_label: 12 } },
  ])("returns null for $case", ({ value }) => {
    // GIVEN
    const notANode = value;

    // WHEN
    const result = parseFilterNode(notANode);

    // THEN
    expect(result).toBeNull();
  });
});
