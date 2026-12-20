import { describe, expect, it } from "vitest";

import { isProfileOrTemplateOwnAttribute } from "@/entities/schema/domain/rules/is-profile-or-template-own-attribute";

import {
  generateNodeSchema,
  generateProfileSchema,
  generateTemplateSchema,
} from "../../../../../tests/fake/schema";

describe("isProfileOrTemplateOwnAttribute", () => {
  it("counts the name and the priority as a profile's own attributes", () => {
    // GIVEN
    const schema = generateProfileSchema();

    // WHEN
    const ownAttributes = ["profile_name", "profile_priority", "description"].filter((fieldName) =>
      isProfileOrTemplateOwnAttribute({ schema, fieldName })
    );

    // THEN
    expect(ownAttributes).toEqual(["profile_name", "profile_priority"]);
  });

  it("counts the name as a template's own attribute", () => {
    // GIVEN
    const schema = generateTemplateSchema();

    // WHEN
    const ownAttributes = ["template_name", "profile_name", "description"].filter((fieldName) =>
      isProfileOrTemplateOwnAttribute({ schema, fieldName })
    );

    // THEN
    expect(ownAttributes).toEqual(["template_name"]);
  });

  it("counts no attribute of an object as its own, whatever its name", () => {
    // GIVEN
    const schema = generateNodeSchema({ namespace: "Infra" });

    // WHEN
    const result = isProfileOrTemplateOwnAttribute({ schema, fieldName: "profile_name" });

    // THEN
    expect(result).toBe(false);
  });
});
