import { hashKey } from "@tanstack/react-query";
import { describe, expect, test } from "vitest";

import { getProposedChangesInfiniteQueryOptions } from "@/entities/proposed-changes/ui/queries/get-proposed-changes.query";

import { generateAttributeSchema, generateNodeSchema } from "../../../../../tests/fake/schema";

const name = generateAttributeSchema({ name: "name" });
const schema = generateNodeSchema({
  kind: "CoreProposedChange",
  attributes: [name],
  relationships: [],
});

const keyOfList = (params: Parameters<typeof getProposedChangesInfiniteQueryOptions>[0]) =>
  hashKey(getProposedChangesInfiniteQueryOptions(params).queryKey);

describe("getProposedChangesInfiniteQueryOptions", () => {
  test("does not share the rows of a list that requests another attribute", () => {
    // GIVEN
    const withRisk = {
      ...schema,
      attributes: [name, generateAttributeSchema({ name: "risk" })],
    };

    // THEN
    expect(keyOfList({ schema: withRisk })).not.toBe(keyOfList({ schema }));
  });

  test("does not share the rows of a list that hides an attribute", () => {
    expect(keyOfList({ schema, getAttributesVisible: () => [] })).not.toBe(keyOfList({ schema }));
  });
});
