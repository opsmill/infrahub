import { describe, expect, it } from "vitest";

import { getFieldMetadataGroups } from "@/shared/components/form/utils/get-field-metadata-groups";

import type { NodeFieldsWithMetadata } from "@/entities/nodes/object/domain/model/node";
import type {
  DataLineage,
  TargetLineage,
} from "@/entities/nodes/object/domain/model/node-metadata";
import {
  GIVEN_METADATA_CHOICES,
  INHERITED_METADATA_CHOICES,
  PROFILE_FIELD_METADATA_CHOICES,
  TEMPLATE_FIELD_METADATA_CHOICES,
} from "@/entities/nodes/object/ui/metadata/metadata-choices";

import { generateNodeAttributeWithMetadata } from "../../../../../tests/fake/node";
import {
  generateAttributeSchema,
  generateNodeSchema,
  generateProfileSchema,
  generateRelationshipSchema,
  generateTemplateSchema,
} from "../../../../../tests/fake/schema";

const NO_SOURCE = { nodes: [], deletedIds: [] };

const OWN_LINEAGE: DataLineage = {
  ownership: { status: "no-owner", origin: { from: "self" } },
  sources: { nodes: [], deletedIds: ["source-old"] },
};

const TARGET_FIELD_LINEAGE: DataLineage = {
  ownership: {
    status: "has-owners",
    origin: { from: "self" },
    owners: { nodes: [], deletedIds: ["owner-old"] },
  },
  sources: NO_SOURCE,
};

const TARGET_LINEAGE: TargetLineage = {
  object: { ownership: null, sources: NO_SOURCE },
  fields: { description: TARGET_FIELD_LINEAGE },
};

const descriptionAttribute = generateAttributeSchema({ name: "description" });
const platformRelationship = generateRelationshipSchema({
  name: "platform",
  kind: "Attribute",
  cardinality: "one",
});
const tagsRelationship = generateRelationshipSchema({
  name: "tags",
  kind: "Attribute",
  cardinality: "many",
});
const groupsRelationship = generateRelationshipSchema({
  name: "member_of_groups",
  kind: "Group",
  cardinality: "many",
});
const parentRelationship = generateRelationshipSchema({
  name: "device",
  kind: "Parent",
  cardinality: "one",
});

const objectSchema = generateNodeSchema({
  kind: "TestInterface",
  attributes: [descriptionAttribute],
  relationships: [platformRelationship, tagsRelationship, groupsRelationship, parentRelationship],
});

const profileSchema = generateProfileSchema({
  kind: "ProfileTestInterface",
  name: "TestInterface",
  attributes: [
    generateAttributeSchema({ name: "profile_name" }),
    generateAttributeSchema({ name: "profile_priority", kind: "Number" }),
    descriptionAttribute,
  ],
  relationships: [platformRelationship, tagsRelationship, groupsRelationship],
});

const templateSchema = generateTemplateSchema({
  kind: "TemplateTestInterface",
  name: "TestInterface",
  attributes: [generateAttributeSchema({ name: "template_name" }), descriptionAttribute],
  relationships: [platformRelationship, tagsRelationship, groupsRelationship, parentRelationship],
});

const initialObject: NodeFieldsWithMetadata = {
  description: generateNodeAttributeWithMetadata({ value: "Uplink", ...OWN_LINEAGE }),
};

const target = { schema: objectSchema, lineage: TARGET_LINEAGE };

const groupIdsOf = (
  schema: typeof profileSchema | typeof templateSchema,
  fieldName: string
): Array<string> => Object.keys(getFieldMetadataGroups({ schema, fieldName, target }));

describe("getFieldMetadataGroups", () => {
  it("gives a plain object's field one unnamed group for its own owners and sources", () => {
    // WHEN
    const groups = getFieldMetadataGroups({
      schema: objectSchema,
      fieldName: "description",
      initialObject,
    });

    // THEN
    expect(groups).toStrictEqual({
      own: { lineage: initialObject.description, metadataChoices: INHERITED_METADATA_CHOICES },
    });
  });

  it("gives a profile's field its own group, then the group it gives to that field of its objects", () => {
    // WHEN
    const groups = getFieldMetadataGroups({
      schema: profileSchema,
      fieldName: "description",
      initialObject,
      target,
    });

    // THEN
    expect(groups).toStrictEqual({
      own: {
        labelPrefix: "Profile",
        lineage: initialObject.description,
        metadataChoices: PROFILE_FIELD_METADATA_CHOICES,
      },
      target: {
        labelPrefix: "Target",
        lineage: TARGET_FIELD_LINEAGE,
        metadataChoices: GIVEN_METADATA_CHOICES,
      },
    });
  });

  it("names a template's own group after the template", () => {
    // WHEN
    const groups = getFieldMetadataGroups({
      schema: templateSchema,
      fieldName: "description",
      target,
    });

    // THEN
    expect(groups).toStrictEqual({
      own: {
        labelPrefix: "Template",
        lineage: undefined,
        metadataChoices: TEMPLATE_FIELD_METADATA_CHOICES,
      },
      target: {
        labelPrefix: "Target",
        lineage: TARGET_FIELD_LINEAGE,
        metadataChoices: GIVEN_METADATA_CHOICES,
      },
    });
  });

  it.each([
    { fieldName: "platform", expectedGroupIds: ["own", "target"] },
    { fieldName: "tags", expectedGroupIds: ["own", "target"] },
    { fieldName: "member_of_groups", expectedGroupIds: ["own"] },
    { fieldName: "profile_name", expectedGroupIds: [] },
    { fieldName: "profile_priority", expectedGroupIds: [] },
  ])(
    "gives the $fieldName field of a profile the groups $expectedGroupIds",
    ({ fieldName, expectedGroupIds }) => {
      // WHEN
      const groupIds = groupIdsOf(profileSchema, fieldName);

      // THEN
      expect(groupIds).toEqual(expectedGroupIds);
    }
  );

  it.each([
    { fieldName: "platform", expectedGroupIds: ["own", "target"] },
    { fieldName: "tags", expectedGroupIds: ["own", "target"] },
    { fieldName: "member_of_groups", expectedGroupIds: ["own"] },
    { fieldName: "device", expectedGroupIds: ["own"] },
    { fieldName: "template_name", expectedGroupIds: [] },
  ])(
    "gives the $fieldName field of a template the groups $expectedGroupIds",
    ({ fieldName, expectedGroupIds }) => {
      // WHEN
      const groupIds = groupIdsOf(templateSchema, fieldName);

      // THEN
      expect(groupIds).toEqual(expectedGroupIds);
    }
  );

  it("gives a profile's field only its own group when the schema of its objects is unknown", () => {
    // WHEN
    const groups = getFieldMetadataGroups({
      schema: profileSchema,
      fieldName: "description",
      target: { schema: null, lineage: null },
    });

    // THEN
    expect(Object.keys(groups)).toEqual(["own"]);
  });

  it("starts a new profile's field with no lineage in either group", () => {
    // WHEN
    const groups = getFieldMetadataGroups({
      schema: profileSchema,
      fieldName: "description",
      target: { schema: objectSchema, lineage: undefined },
    });

    // THEN
    expect(groups.own?.lineage).toBeUndefined();
    expect(groups.target?.lineage).toBeUndefined();
  });
});
