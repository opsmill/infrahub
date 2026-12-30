import { hashKey } from "@tanstack/react-query";
import { describe, expect, test } from "vitest";

import { getObjectRelationshipsQueryOptions } from "@/entities/nodes/relationships/ui/queries/get-object-relationships.query";
import type { NodeSchema } from "@/entities/schema/domain/model/schema";

import {
  generateAttributeSchema,
  generateNodeSchema,
  generateRelationshipSchema,
} from "../../../../../../tests/fake/schema";

const name = generateAttributeSchema({ name: "name" });
const interfaceSchema = generateNodeSchema({
  kind: "InfraInterface",
  attributes: [name],
  relationships: [],
});

const keyOfList = (relationshipSchema: NodeSchema) =>
  hashKey(
    getObjectRelationshipsQueryOptions({
      parentKind: "InfraDevice",
      parentId: "device-1",
      relationshipName: "interfaces",
      relationshipSchema,
      branchName: "main",
      atDate: null,
    }).queryKey
  );

describe("getObjectRelationshipsQueryOptions", () => {
  test.each([
    {
      difference: "another attribute",
      schema: {
        ...interfaceSchema,
        attributes: [name, generateAttributeSchema({ name: "speed" })],
      },
    },
    {
      difference: "another relationship",
      schema: {
        ...interfaceSchema,
        relationships: [generateRelationshipSchema({ name: "tags", kind: "Attribute" })],
      },
    },
    { difference: "another kind of peer", schema: { ...interfaceSchema, kind: "InfraLag" } },
  ])("does not share the rows of a list that requests $difference", ({ schema }) => {
    expect(keyOfList(schema)).not.toBe(keyOfList(interfaceSchema));
  });

  test("shares the rows of a list that requests the same fields", () => {
    expect(keyOfList({ ...interfaceSchema, label: "Port" })).toBe(keyOfList(interfaceSchema));
  });
});
