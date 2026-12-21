import { describe, expect, it } from "vitest";

import { getDataDisplayFields } from "@/entities/nodes/object/domain/rules/get-data-display-fields";

import {
  generateAttributeSchema,
  generateNodeSchema,
  generateRelationshipSchema,
} from "../../../../../../tests/fake/schema";

const fieldNames = (fields: Array<{ name: string }>) => fields.map((field) => field.name);

const schema = generateNodeSchema({
  attributes: [
    generateAttributeSchema({ name: "description", order_weight: 3000 }),
    generateAttributeSchema({ name: "name", order_weight: 1000 }),
  ],
  relationships: [
    generateRelationshipSchema({
      name: "site",
      kind: "Attribute",
      cardinality: "one",
      order_weight: 2000,
    }),
    generateRelationshipSchema({
      name: "interfaces",
      kind: "Component",
      cardinality: "many",
      order_weight: 1500,
    }),
    generateRelationshipSchema({
      name: "member_of_groups",
      kind: "Group",
      cardinality: "many",
      order_weight: 4000,
    }),
  ],
});

describe("getDataDisplayFields", () => {
  it("returns the attributes and the summary relationships by order weight", () => {
    // GIVEN
    const params = { objectSchema: schema };

    // WHEN
    const fields = getDataDisplayFields(params);

    // THEN
    expect(fieldNames(fields)).toEqual(["name", "site", "description"]);
  });

  it("leaves out the excluded relationships", () => {
    // GIVEN
    const params = { objectSchema: schema, excludeRelationships: ["site"] };

    // WHEN
    const fields = getDataDisplayFields(params);

    // THEN
    expect(fieldNames(fields)).toEqual(["name", "description"]);
  });

  it("keeps only the fields it is given by name", () => {
    // GIVEN
    const params = { objectSchema: schema, fieldNames: ["description", "site"] };

    // WHEN
    const fields = getDataDisplayFields(params);

    // THEN
    expect(fieldNames(fields)).toEqual(["site", "description"]);
  });
});
