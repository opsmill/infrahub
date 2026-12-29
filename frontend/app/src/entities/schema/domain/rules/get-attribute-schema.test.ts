import { describe, expect, it } from "vitest";

import { generateAttributeSchema, generateNodeSchema } from "../../../../../tests/fake/schema";
import { getAttributeSchema } from "./get-attribute-schema";

describe("getAttributeSchema", () => {
  it("finds an attribute by its name", () => {
    // GIVEN
    const nameAttribute = generateAttributeSchema({ name: "name" });
    const schema = generateNodeSchema({
      attributes: [generateAttributeSchema({ name: "description" }), nameAttribute],
    });

    // WHEN
    const result = getAttributeSchema({ schema, attributeName: "name" });

    // THEN
    expect(result).toBe(nameAttribute);
  });

  it("returns null when the schema has no attribute with that name", () => {
    // GIVEN
    const schema = generateNodeSchema({
      attributes: [generateAttributeSchema({ name: "description" })],
    });

    // WHEN
    const result = getAttributeSchema({ schema, attributeName: "name" });

    // THEN
    expect(result).toBeNull();
  });

  it("returns null when the schema has no attributes", () => {
    // GIVEN
    const schema = generateNodeSchema({ attributes: undefined });

    // WHEN
    const result = getAttributeSchema({ schema, attributeName: "name" });

    // THEN
    expect(result).toBeNull();
  });
});
