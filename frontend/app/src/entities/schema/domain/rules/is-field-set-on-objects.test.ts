import { describe, expect, it } from "vitest";

import { isFieldSetOnObjects } from "@/entities/schema/domain/rules/is-field-set-on-objects";

import {
  generateAttributeSchema,
  generateNodeSchema,
  generateProfileSchema,
  generateRelationshipSchema,
  generateTemplateSchema,
} from "../../../../../tests/fake/schema";

const relationship = (
  name: string,
  kind: "Attribute" | "Generic" | "Group" | "Parent" | "Profile"
) => generateRelationshipSchema({ name, kind, read_only: false });

const objectSchema = generateNodeSchema({
  kind: "TestDevice",
  attributes: [generateAttributeSchema({ name: "description" })],
  relationships: [
    relationship("platform", "Attribute"),
    relationship("artifacts", "Generic"),
    relationship("member_of_groups", "Group"),
    relationship("rack", "Parent"),
    relationship("profiles", "Profile"),
    { ...relationship("primary_address", "Attribute"), read_only: true },
  ],
});

const relationshipsOfTemplateOrProfile = [
  ...(objectSchema.relationships ?? []),
  relationship("member_of_groups_for_instances", "Generic"),
];

const fieldNames = [
  "profile_name",
  "template_name",
  "description",
  "platform",
  "artifacts",
  "member_of_groups",
  "rack",
  "profiles",
  "primary_address",
  "member_of_groups_for_instances",
];

describe("isFieldSetOnObjects", () => {
  it("a profile sets the attributes of its objects and the relationships that support profiles", () => {
    // GIVEN
    const schema = generateProfileSchema({ relationships: relationshipsOfTemplateOrProfile });

    // WHEN
    const setFields = fieldNames.filter((fieldName) =>
      isFieldSetOnObjects({ schema, objectSchema, fieldName })
    );

    // THEN
    expect(setFields).toEqual(["description", "platform", "artifacts"]);
  });

  it("a template sets the attributes of its objects and copies only attribute, generic and profile relationships", () => {
    // GIVEN
    const schema = generateTemplateSchema({ relationships: relationshipsOfTemplateOrProfile });

    // WHEN
    const setFields = fieldNames.filter((fieldName) =>
      isFieldSetOnObjects({ schema, objectSchema, fieldName })
    );

    // THEN
    expect(setFields).toEqual([
      "description",
      "platform",
      "artifacts",
      "profiles",
      "primary_address",
    ]);
  });
});
