import { describe, expect, it } from "vitest";

import { canInheritOwnersFromParent } from "@/entities/schema/domain/rules/can-inherit-owners-from-parent";

import { generateNodeSchema, generateRelationshipSchema } from "../../../../../tests/fake/schema";

describe("canInheritOwnersFromParent", () => {
  it("inherits owners through a Parent relationship", () => {
    // GIVEN
    const schema = generateNodeSchema({
      relationships: [generateRelationshipSchema({ name: "device", kind: "Parent" })],
    });

    // WHEN
    const result = canInheritOwnersFromParent(schema);

    // THEN
    expect(result).toBe(true);
  });

  it("inherits owners from the parent of a hierarchy", () => {
    // GIVEN
    const schema = generateNodeSchema({
      relationships: [generateRelationshipSchema({ name: "parent", kind: "Hierarchy" })],
    });

    // WHEN
    const result = canInheritOwnersFromParent(schema);

    // THEN
    expect(result).toBe(true);
  });

  it("inherits no owners from the children of a hierarchy or from a component", () => {
    // GIVEN
    const schema = generateNodeSchema({
      relationships: [
        generateRelationshipSchema({ name: "children", kind: "Hierarchy" }),
        generateRelationshipSchema({ name: "interfaces", kind: "Component" }),
      ],
    });

    // WHEN
    const result = canInheritOwnersFromParent(schema);

    // THEN
    expect(result).toBe(false);
  });
});
