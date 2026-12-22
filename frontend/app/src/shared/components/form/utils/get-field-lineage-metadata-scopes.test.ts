import { describe, expect, it } from "vitest";

import { getFieldLineageMetadataScopes } from "@/shared/components/form/utils/get-field-lineage-metadata-scopes";

import type { NodeFieldsWithMetadata } from "@/entities/nodes/object/domain/model/node";
import type {
  LineageMetadata,
  TargetLineageMetadata,
} from "@/entities/nodes/object/domain/model/node-metadata";
import {
  INHERITED_LINEAGE_METADATA_CHOICES,
  PROFILE_FIELD_LINEAGE_METADATA_CHOICES,
  TARGET_LINEAGE_METADATA_CHOICES,
  TEMPLATE_FIELD_LINEAGE_METADATA_CHOICES,
} from "@/entities/nodes/object/ui/metadata/lineage-metadata-choices";

import { generateNodeAttributeWithMetadata } from "../../../../../tests/fake/node";
import {
  generateAttributeSchema,
  generateNodeSchema,
  generateProfileSchema,
  generateRelationshipSchema,
  generateTemplateSchema,
} from "../../../../../tests/fake/schema";

const NO_SOURCE = { nodes: [], deletedIds: [] };

const OWN_LINEAGE: LineageMetadata = {
  ownership: { status: "no-owner", origin: { from: "self" } },
  sources: { nodes: [], deletedIds: ["source-old"] },
};

const TARGET_FIELD_LINEAGE: LineageMetadata = {
  ownership: {
    status: "has-owners",
    origin: { from: "self" },
    owners: { nodes: [], deletedIds: ["owner-old"] },
  },
  sources: NO_SOURCE,
};

const TARGET_LINEAGE: TargetLineageMetadata = {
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

const currentObject: NodeFieldsWithMetadata = {
  description: generateNodeAttributeWithMetadata({ value: "Uplink", ...OWN_LINEAGE }),
};

const target = { schema: objectSchema, lineage: TARGET_LINEAGE };

const scopesOf = (
  schema: typeof profileSchema | typeof templateSchema,
  fieldName: string
): Array<string> => Object.keys(getFieldLineageMetadataScopes({ schema, fieldName, target }));

describe("getFieldLineageMetadataScopes", () => {
  it("gives a plain object's field one unnamed scope for its own owners and sources", () => {
    // WHEN
    const scopes = getFieldLineageMetadataScopes({
      schema: objectSchema,
      fieldName: "description",
      currentObject,
    });

    // THEN
    expect(scopes).toStrictEqual({
      own: {
        lineage: currentObject.description,
        lineageMetadataChoices: INHERITED_LINEAGE_METADATA_CHOICES,
      },
    });
  });

  it("gives a profile's field its own scope, then the scope it gives to that field of its objects", () => {
    // WHEN
    const scopes = getFieldLineageMetadataScopes({
      schema: profileSchema,
      fieldName: "description",
      currentObject,
      target,
    });

    // THEN
    expect(scopes).toStrictEqual({
      own: {
        labelPrefix: "Profile",
        lineage: currentObject.description,
        lineageMetadataChoices: PROFILE_FIELD_LINEAGE_METADATA_CHOICES,
      },
      target: {
        labelPrefix: "Target",
        lineage: TARGET_FIELD_LINEAGE,
        lineageMetadataChoices: TARGET_LINEAGE_METADATA_CHOICES,
      },
    });
  });

  it("names a template's own scope after the template", () => {
    // WHEN
    const scopes = getFieldLineageMetadataScopes({
      schema: templateSchema,
      fieldName: "description",
      target,
    });

    // THEN
    expect(scopes).toStrictEqual({
      own: {
        labelPrefix: "Template",
        lineage: undefined,
        lineageMetadataChoices: TEMPLATE_FIELD_LINEAGE_METADATA_CHOICES,
      },
      target: {
        labelPrefix: "Target",
        lineage: TARGET_FIELD_LINEAGE,
        lineageMetadataChoices: TARGET_LINEAGE_METADATA_CHOICES,
      },
    });
  });

  it.each([
    { fieldName: "platform", expectedScopes: ["own", "target"] },
    { fieldName: "tags", expectedScopes: ["own", "target"] },
    { fieldName: "member_of_groups", expectedScopes: ["own"] },
    { fieldName: "profile_name", expectedScopes: [] },
    { fieldName: "profile_priority", expectedScopes: [] },
  ])(
    "gives the $fieldName field of a profile the scopes $expectedScopes",
    ({ fieldName, expectedScopes }) => {
      // WHEN
      const scopes = scopesOf(profileSchema, fieldName);

      // THEN
      expect(scopes).toEqual(expectedScopes);
    }
  );

  it.each([
    { fieldName: "platform", expectedScopes: ["own", "target"] },
    { fieldName: "tags", expectedScopes: ["own", "target"] },
    { fieldName: "member_of_groups", expectedScopes: ["own"] },
    { fieldName: "device", expectedScopes: ["own"] },
    { fieldName: "template_name", expectedScopes: [] },
  ])(
    "gives the $fieldName field of a template the scopes $expectedScopes",
    ({ fieldName, expectedScopes }) => {
      // WHEN
      const scopes = scopesOf(templateSchema, fieldName);

      // THEN
      expect(scopes).toEqual(expectedScopes);
    }
  );

  it("gives a profile's field only its own scope when the schema of its objects is unknown", () => {
    // WHEN
    const scopes = getFieldLineageMetadataScopes({
      schema: profileSchema,
      fieldName: "description",
      target: { schema: null, lineage: null },
    });

    // THEN
    expect(Object.keys(scopes)).toEqual(["own"]);
  });

  it("starts a new profile's field with no lineage in either scope", () => {
    // WHEN
    const scopes = getFieldLineageMetadataScopes({
      schema: profileSchema,
      fieldName: "description",
      target: { schema: objectSchema, lineage: undefined },
    });

    // THEN
    expect(scopes.own?.lineage).toBeUndefined();
    expect(scopes.target?.lineage).toBeUndefined();
  });
});
