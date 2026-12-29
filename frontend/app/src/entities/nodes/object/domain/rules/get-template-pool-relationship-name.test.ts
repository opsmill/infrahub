import { describe, expect, it } from "vitest";

import {
  generateNodeSchema,
  generateRelationshipSchema,
} from "../../../../../../tests/fake/schema";
import { getTemplatePoolRelationshipName } from "./get-template-pool-relationship-name";

describe("getTemplatePoolRelationshipName", () => {
  it("names the relationship a template holds a pool through for the field", () => {
    // GIVEN
    const schema = generateNodeSchema({
      relationships: [
        generateRelationshipSchema({ name: "primary_address", cardinality: "one" }),
        generateRelationshipSchema({
          name: "primary_address_from_resource_pool",
          cardinality: "one",
        }),
      ],
    });

    // WHEN
    const name = getTemplatePoolRelationshipName({ schema, fieldName: "primary_address" });

    // THEN
    expect(name).toBe("primary_address_from_resource_pool");
  });

  it("gives nothing when the schema has no pool relationship for the field", () => {
    // GIVEN
    const schema = generateNodeSchema({
      relationships: [generateRelationshipSchema({ name: "primary_address", cardinality: "one" })],
    });

    // WHEN
    const name = getTemplatePoolRelationshipName({ schema, fieldName: "primary_address" });

    // THEN
    expect(name).toBeUndefined();
  });
});
