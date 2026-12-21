import { describe, expect, it } from "vitest";

import { hasExtraFields } from "@/entities/nodes/object/domain/rules/has-extra-fields";

import {
  generateAttributeSchema,
  generateRelationshipSchema,
} from "../../../../../../tests/fake/schema";

describe("hasExtraFields", () => {
  it("returns true when an attribute has display extra", () => {
    // GIVEN
    const fields = [
      generateAttributeSchema({ display: "default" }),
      generateAttributeSchema({ display: "extra" }),
    ];

    // WHEN
    const result = hasExtraFields(fields);

    // THEN
    expect(result).toBe(true);
  });

  it("returns true when a relationship has display extra", () => {
    // GIVEN
    const fields = [generateRelationshipSchema({ display: "extra" })];

    // WHEN
    const result = hasExtraFields(fields);

    // THEN
    expect(result).toBe(true);
  });

  it("returns false when no field has display extra", () => {
    // GIVEN
    const fields = [
      generateAttributeSchema({ display: "default" }),
      generateRelationshipSchema({ display: "default" }),
    ];

    // WHEN
    const result = hasExtraFields(fields);

    // THEN
    expect(result).toBe(false);
  });

  it("returns false for no field", () => {
    // GIVEN
    const fields: Parameters<typeof hasExtraFields>[0] = [];

    // WHEN
    const result = hasExtraFields(fields);

    // THEN
    expect(result).toBe(false);
  });
});
