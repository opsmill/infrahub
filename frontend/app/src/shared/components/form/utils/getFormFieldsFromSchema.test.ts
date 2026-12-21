import { describe, expect, it } from "vitest";

import {
  RELATIONSHIP_BULK_ADD_PREFIX,
  RELATIONSHIP_BULK_REMOVE_PREFIX,
} from "@/shared/components/form/constants";
import { getFormFieldsFromSchema } from "@/shared/components/form/utils/getFormFieldsFromSchema";

import type { NodeCore, NodeFieldsWithMetadata } from "@/entities/nodes/object/domain/model/node";
import type { TargetLineageMetadata } from "@/entities/nodes/object/domain/model/node-metadata";
import {
  INHERITED_LINEAGE_METADATA_CHOICES,
  PROFILE_FIELD_LINEAGE_METADATA_CHOICES,
  TARGET_LINEAGE_METADATA_CHOICES,
} from "@/entities/nodes/object/ui/metadata/lineage-metadata-choices";
import { FROM_RESOURCE_POOL_SUFFIX } from "@/entities/resource-manager/domain/model/pool";
import { ATTRIBUTE_KIND } from "@/entities/schema/domain/model/attribute-kind";
import type { ModelSchema } from "@/entities/schema/domain/model/schema";

import { generateNodeAttributeWithMetadata } from "../../../../../tests/fake/node";
import {
  generateAttributeSchema,
  generateNodeSchema,
  generateProfileSchema,
  generateRelationshipSchema,
  generateTemplateSchema,
} from "../../../../../tests/fake/schema";

function buildOwner(id: string, displayLabel: string): NodeCore {
  return { id, display_label: displayLabel, hfid: null, __typename: "CoreAccount" };
}

describe("getFormFieldsFromSchema", () => {
  it("returns no fields if schema has no attributes nor relationships", () => {
    // GIVEN
    const schema = {} as ModelSchema;

    // WHEN
    const fields = getFormFieldsFromSchema({ schema, isDefaultBranch: true });

    // THEN
    expect(fields.length).to.equal(0);
  });

  it("returns no fields that are read only", () => {
    // GIVEN
    const schema = {
      attributes: [generateAttributeSchema({ read_only: true })],
      relationships: [generateRelationshipSchema({ read_only: true })],
    } as ModelSchema;

    // WHEN
    const fields = getFormFieldsFromSchema({ schema, isDefaultBranch: true });

    // THEN
    expect(fields.length).to.equal(0);
  });

  it("returns fields ordered by order_weight", () => {
    // GIVEN
    const schema = {
      attributes: [
        generateAttributeSchema({ name: "third", order_weight: 3 }),
        generateAttributeSchema({ name: "first", order_weight: 1 }),
      ],
      relationships: [generateRelationshipSchema({ name: "second", order_weight: 2 })],
    } as ModelSchema;

    // WHEN
    const fields = getFormFieldsFromSchema({ schema, isDefaultBranch: true });

    // THEN
    expect(fields.length).to.equal(3);
    expect(fields[0]!.name).to.equal("first");
    expect(fields[1]!.name).to.equal("second");
    expect(fields[2]!.name).to.equal("third");
  });

  it("should map a text attribute correctly", () => {
    // GIVEN
    const attribute = generateAttributeSchema({ kind: "Text" });

    const schema = {
      attributes: [attribute],
    } as ModelSchema;

    // WHEN
    const fields = getFormFieldsFromSchema({ schema, isDefaultBranch: true });

    // THEN
    expect(fields.length).to.equal(1);
    expect(fields[0]).toEqual({
      defaultValue: { source: { type: "schema" }, value: null },
      isBulkUpdate: false,
      attribute,
      description: "description",
      disabled: false,
      name: "name",
      label: "Name",
      type: "Text",
      unique: false,
      rules: {
        required: false,
        validate: expect.any(Function),
      },
    });
  });

  it("should map a HashedPassword attribute correctly", () => {
    // GIVEN
    const attribute = generateAttributeSchema({
      label: "Password",
      name: "password",
      kind: "HashedPassword",
    });

    const schema = {
      attributes: [attribute],
    } as ModelSchema;

    // WHEN
    const fields = getFormFieldsFromSchema({ schema, isDefaultBranch: true });

    // THEN
    expect(fields.length).to.equal(1);
    expect(fields[0]).toEqual({
      defaultValue: { source: { type: "schema" }, value: null },
      isBulkUpdate: false,
      attribute,
      description: "description",
      disabled: false,
      name: "password",
      label: "Password",
      type: "HashedPassword",
      unique: false,
      rules: {
        required: false,
        validate: expect.any(Function),
      },
    });
  });

  it("should map a URL attribute correctly", () => {
    // GIVEN
    const attribute = generateAttributeSchema({ label: "Url", name: "url", kind: "URL" });

    const schema = {
      attributes: [attribute],
    } as ModelSchema;

    // WHEN
    const fields = getFormFieldsFromSchema({ schema, isDefaultBranch: true });

    // THEN
    expect(fields.length).to.equal(1);
    expect(fields[0]).toEqual({
      defaultValue: { source: { type: "schema" }, value: null },
      isBulkUpdate: false,
      attribute,
      description: "description",
      disabled: false,
      name: "url",
      label: "Url",
      type: "URL",
      unique: false,
      rules: {
        required: false,
        validate: expect.any(Function),
      },
    });
  });

  it("should map a JSON attribute correctly", () => {
    // GIVEN
    const attribute = generateAttributeSchema({
      label: "Parameters",
      name: "parameters",
      kind: "JSON",
    });

    const schema = {
      attributes: [attribute],
    } as ModelSchema;

    // WHEN
    const fields = getFormFieldsFromSchema({ schema, isDefaultBranch: true });

    // THEN
    expect(fields.length).to.equal(1);
    expect(fields[0]).toEqual({
      defaultValue: { source: { type: "schema" }, value: null },
      isBulkUpdate: false,
      attribute,
      description: "description",
      disabled: false,
      name: "parameters",
      label: "Parameters",
      type: "JSON",
      unique: false,
      rules: {
        required: false,
        validate: expect.any(Function),
      },
    });
  });

  it("should map a Dropdown attribute correctly", () => {
    // GIVEN
    const attribute = generateAttributeSchema({
      default_value: "address",
      label: "Member Type",
      name: "member_type",
      kind: "Dropdown",
      choices: [
        {
          id: null,
          state: "present",
          name: "prefix",
          description: "Prefix serves as container for other prefixes",
          color: "#ed6a5a",
          label: "Prefix",
        },
        {
          id: null,
          state: "present",
          name: "address",
          description: "Prefix serves as subnet for IP addresses",
          color: "#f4f1bb",
          label: "Address",
        },
      ],
    });

    const schema = {
      attributes: [attribute],
    } as ModelSchema;

    // WHEN
    const fields = getFormFieldsFromSchema({ schema, isDefaultBranch: true });

    // THEN
    expect(fields.length).to.equal(1);
    expect(fields[0]).toEqual({
      defaultValue: { source: { type: "schema" }, value: "address" },
      isBulkUpdate: false,
      attribute,
      description: "description",
      disabled: false,
      name: "member_type",
      label: "Member Type",
      type: "Dropdown",
      rules: {
        required: false,
        validate: expect.any(Function),
      },
      items: [
        {
          value: "prefix",
          label: "Prefix",
          description: "Prefix serves as container for other prefixes",
          color: "#ed6a5a",
        },
        {
          value: "address",
          label: "Address",
          description: "Prefix serves as subnet for IP addresses",
          color: "#f4f1bb",
        },
      ],
      schema,
      unique: false,
    });
  });

  it("should map a enum attribute correctly", () => {
    // GIVEN
    const attribute = generateAttributeSchema({
      kind: "Number",
      enum: [1, 2, 3],
      unique: false,
      optional: false,
    });

    const schema = {
      attributes: [attribute],
    } as ModelSchema;

    // WHEN
    const fields = getFormFieldsFromSchema({ schema, isDefaultBranch: true });

    // THEN
    expect(fields.length).to.equal(1);
    expect(fields[0]).toEqual({
      defaultValue: { source: { type: "schema" }, value: null },
      isBulkUpdate: false,
      attribute,
      description: "description",
      disabled: false,
      name: "name",
      label: "Name",
      type: "enum",
      rules: {
        required: true,
        validate: expect.any(Function),
      },
      items: [1, 2, 3],
      schema,
      unique: false,
    });
  });

  it("should disable a field if permission is DENY", () => {
    // GIVEN
    const attribute = generateAttributeSchema();

    const schema = {
      attributes: [attribute],
    } as ModelSchema;

    const currentObject: NodeFieldsWithMetadata = {
      name: generateNodeAttributeWithMetadata({
        owner: buildOwner("17dd42a7-d547-60af-3111-c51b4b2fc72e", "Architecture Team"),
        permissions: { edit: "DENY" },
        value: "test-value",
      }),
    };

    // WHEN
    const fields = getFormFieldsFromSchema({ schema, currentObject, isDefaultBranch: true });

    // THEN
    expect(fields.length).to.equal(1);
    expect(fields[0]).toEqual({
      defaultValue: { source: { type: "user" }, value: "test-value" },
      isBulkUpdate: false,
      attribute,
      description: "description",
      disabled: true,
      name: "name",
      label: "Name",
      type: "Text",
      unique: false,
      rules: {
        required: false,
        validate: expect.any(Function),
      },
    });
  });

  it("should enable a field if permission is ALLOW_ALL", () => {
    // GIVEN
    const attribute = generateAttributeSchema();

    const schema = {
      attributes: [attribute],
    } as ModelSchema;

    const currentObject: NodeFieldsWithMetadata = {
      name: generateNodeAttributeWithMetadata({
        owner: buildOwner("17dd42a7-d547-60af-3111-c51b4b2fc72e", "Architecture Team"),
        permissions: { edit: "ALLOW" },
        value: "test-value",
      }),
    };

    // WHEN
    const fields = getFormFieldsFromSchema({ schema, currentObject, isDefaultBranch: true });

    // THEN
    expect(fields.length).to.equal(1);
    expect(fields[0]).toEqual({
      defaultValue: { source: { type: "user" }, value: "test-value" },
      isBulkUpdate: false,
      attribute,
      description: "description",
      disabled: false,
      name: "name",
      label: "Name",
      type: "Text",
      unique: false,
      rules: {
        required: false,
        validate: expect.any(Function),
      },
    });
  });

  it("should enable a field if permission is ALLOW_DEFAULT and current branch is default", () => {
    // GIVEN
    const attribute = generateAttributeSchema();

    const schema = {
      attributes: [attribute],
    } as ModelSchema;

    const currentObject: NodeFieldsWithMetadata = {
      name: generateNodeAttributeWithMetadata({
        owner: buildOwner("17dd42a7-d547-60af-3111-c51b4b2fc72e", "Architecture Team"),
        permissions: { edit: "ALLOW_DEFAULT" },
        value: "test-value",
      }),
    };

    // WHEN
    const fields = getFormFieldsFromSchema({ schema, currentObject, isDefaultBranch: true });

    // THEN
    expect(fields.length).to.equal(1);
    expect(fields[0]).toEqual({
      defaultValue: { source: { type: "user" }, value: "test-value" },
      isBulkUpdate: false,
      attribute,
      description: "description",
      disabled: false,
      name: "name",
      label: "Name",
      type: "Text",
      unique: false,
      rules: {
        required: false,
        validate: expect.any(Function),
      },
    });
  });

  it("should disable a field if permission is ALLOW_DEFAULT and current branch is not default", () => {
    // GIVEN
    const attribute = generateAttributeSchema();

    const schema = {
      attributes: [attribute],
    } as ModelSchema;

    const currentObject: NodeFieldsWithMetadata = {
      name: generateNodeAttributeWithMetadata({
        owner: buildOwner("17dd42a7-d547-60af-3111-c51b4b2fc72e", "Architecture Team"),
        permissions: { edit: "ALLOW_DEFAULT" },
        value: "test-value",
      }),
    };

    // WHEN
    const fields = getFormFieldsFromSchema({ schema, currentObject, isDefaultBranch: false });

    // THEN
    expect(fields.length).to.equal(1);
    expect(fields[0]).toEqual({
      defaultValue: { source: { type: "user" }, value: "test-value" },
      isBulkUpdate: false,
      attribute,
      description: "description",
      disabled: true,
      name: "name",
      label: "Name",
      type: "Text",
      unique: false,
      rules: {
        required: false,
        validate: expect.any(Function),
      },
    });
  });

  it("should disable a field if permission is ALLOW_OTHER and current branch is default", () => {
    // GIVEN
    const attribute = generateAttributeSchema();

    const schema = {
      attributes: [attribute],
    } as ModelSchema;

    const currentObject: NodeFieldsWithMetadata = {
      name: generateNodeAttributeWithMetadata({
        owner: buildOwner("17dd42a7-d547-60af-3111-c51b4b2fc72e", "Architecture Team"),
        permissions: { edit: "ALLOW_OTHER" },
        value: "test-value",
      }),
    };

    // WHEN
    const fields = getFormFieldsFromSchema({ schema, currentObject, isDefaultBranch: true });

    // THEN
    expect(fields.length).to.equal(1);
    expect(fields[0]).toEqual({
      defaultValue: { source: { type: "user" }, value: "test-value" },
      isBulkUpdate: false,
      attribute,
      description: "description",
      disabled: true,
      name: "name",
      label: "Name",
      type: "Text",
      unique: false,
      rules: {
        required: false,
        validate: expect.any(Function),
      },
    });
  });

  it("should disable a field if permission is ALLOW_OTHER and current branch is not default", () => {
    // GIVEN
    const attribute = generateAttributeSchema();

    const schema = {
      attributes: [attribute],
    } as ModelSchema;

    const currentObject: NodeFieldsWithMetadata = {
      name: generateNodeAttributeWithMetadata({
        owner: buildOwner("17dd42a7-d547-60af-3111-c51b4b2fc72e", "Architecture Team"),
        permissions: { edit: "ALLOW_OTHER" },
        value: "test-value",
      }),
    };

    // WHEN
    const fields = getFormFieldsFromSchema({ schema, currentObject, isDefaultBranch: false });

    // THEN
    expect(fields.length).to.equal(1);
    expect(fields[0]).toEqual({
      defaultValue: { source: { type: "user" }, value: "test-value" },
      isBulkUpdate: false,
      attribute,
      description: "description",
      disabled: false,
      name: "name",
      label: "Name",
      type: "Text",
      unique: false,
      rules: {
        required: false,
        validate: expect.any(Function),
      },
    });
  });

  it("removes unique fields when isBulkUpdate is true", () => {
    // GIVEN
    const uniqueAttribute = generateAttributeSchema({ name: "unique_field", unique: true });
    const notUniqueAttribute = generateAttributeSchema({ name: "non_unique_field", unique: false });

    const schema = {
      attributes: [uniqueAttribute, notUniqueAttribute],
    } as ModelSchema;

    // WHEN
    const fields = getFormFieldsFromSchema({ schema, isBulkUpdate: true, isDefaultBranch: true });

    // THEN
    expect(fields.length).to.equal(1);
    expect(fields[0]?.name).to.equal("non_unique_field");
  });

  it("removes required validation when isBulkUpdate is true", () => {
    // GIVEN
    const attribute = generateAttributeSchema({ name: "required_field", optional: false });
    const relationship = generateRelationshipSchema({ name: "required_rel", optional: false });

    const schema = {
      attributes: [attribute],
      relationships: [relationship],
    } as ModelSchema;

    // WHEN
    const fields = getFormFieldsFromSchema({ schema, isBulkUpdate: true, isDefaultBranch: true });

    // THEN
    expect(fields[0]?.rules?.required).to.equal(false);
    expect(fields[1]?.rules?.required).to.equal(false);
  });

  it("should display add and remvoe fields for relationship of cardinality many in bulk edit", () => {
    const relationshipMany = generateRelationshipSchema({
      name: "cardinality_many",
      cardinality: "many",
      order_weight: 1,
    });
    const relationshipOne = generateRelationshipSchema({
      name: "cardinality_one",
      cardinality: "one",
      order_weight: 2,
    });

    const schema = {
      relationships: [relationshipMany, relationshipOne],
    } as ModelSchema;

    // WHEN
    const fields = getFormFieldsFromSchema({ schema, isBulkUpdate: true, isDefaultBranch: true });

    // THEN
    expect(fields[0]?.name).to.equal(`${RELATIONSHIP_BULK_ADD_PREFIX}cardinality_many`);
    expect(fields[0]?.type).to.equal("relationship-add");
    expect(fields[1]?.name).to.equal(`${RELATIONSHIP_BULK_REMOVE_PREFIX}cardinality_many`);
    expect(fields[1]?.type).to.equal("relationship-remove");
    expect(fields[2]?.name).to.equal("cardinality_one");
  });

  it("should exclude relationships ending with _from_resource_pool", () => {
    // GIVEN
    const mainRelationship = generateRelationshipSchema({
      name: "ip_address",
      order_weight: 1,
    });
    const poolRelationship = generateRelationshipSchema({
      name: `ip_address${FROM_RESOURCE_POOL_SUFFIX}`,
      order_weight: 2,
    });

    const schema = {
      relationships: [mainRelationship, poolRelationship],
    } as ModelSchema;

    // WHEN
    const fields = getFormFieldsFromSchema({ schema, isDefaultBranch: true });

    // THEN
    expect(fields.length).to.equal(1);
    expect(fields[0]?.name).to.equal("ip_address");
  });

  it("leaves a number field's pool options unset when no pools are supplied", () => {
    const attribute = generateAttributeSchema({
      name: "weight",
      kind: ATTRIBUTE_KIND.NUMBER,
    });
    const poolRelationship = generateRelationshipSchema({
      name: `weight${FROM_RESOURCE_POOL_SUFFIX}`,
      peer: "CoreNumberPool",
      cardinality: "one",
      optional: true,
    });

    const schema = {
      kind: "TestTemplate",
      attributes: [attribute],
      relationships: [poolRelationship],
    } as ModelSchema;

    const fields = getFormFieldsFromSchema({ schema, isDefaultBranch: true });

    expect(fields[0]?.pool?.options).to.equal(undefined);
  });
});

describe("getFormFieldsFromSchema - metadata", () => {
  const schema = {
    attributes: [generateAttributeSchema({ name: "description" })],
    relationships: [],
  } as unknown as ModelSchema;
  const networkTeam = buildOwner("network-team", "Network team");

  it("adds no owners or sources unless the form asks for them", () => {
    // GIVEN
    const currentObject = {
      description: generateNodeAttributeWithMetadata({
        ownership: {
          status: "has-owners",
          origin: { from: "self" },
          owners: { nodes: [networkTeam], deletedIds: [] },
        },
      }),
    } as NodeFieldsWithMetadata;

    // WHEN
    const [field] = getFormFieldsFromSchema({ schema, currentObject, isDefaultBranch: true });

    // THEN
    expect(field?.defaultValue).not.toHaveProperty("metadata");
  });

  it("starts a new object's field with inherited owners and no source", () => {
    // GIVEN
    const currentObject = undefined;

    // WHEN
    const [field] = getFormFieldsFromSchema({
      schema,
      currentObject,
      isDefaultBranch: true,
      withLineageMetadata: true,
    });

    // THEN
    expect(field?.defaultValue?.metadata).toStrictEqual({
      own: { owners: { status: "not-set" }, sources: { nodes: [], deletedIds: [] } },
    });
  });

  it("starts an edited field from the owners it holds itself", () => {
    // GIVEN
    const currentObject = {
      description: generateNodeAttributeWithMetadata({
        ownership: {
          status: "has-owners",
          origin: { from: "self" },
          owners: { nodes: [networkTeam], deletedIds: [] },
        },
        sources: { nodes: [], deletedIds: ["repo-old"] },
      }),
    } as NodeFieldsWithMetadata;

    // WHEN
    const [field] = getFormFieldsFromSchema({
      schema,
      currentObject,
      isDefaultBranch: true,
      withLineageMetadata: true,
    });

    // THEN
    expect(field?.defaultValue?.metadata).toStrictEqual({
      own: {
        owners: { status: "has-owners", owners: { nodes: [networkTeam], deletedIds: [] } },
        sources: { nodes: [], deletedIds: ["repo-old"] },
      },
    });
  });

  it("starts an edited field with inherited owners when its owners come from elsewhere", () => {
    // GIVEN
    const currentObject = {
      description: generateNodeAttributeWithMetadata({
        ownership: {
          status: "has-owners",
          origin: { from: "object" },
          owners: { nodes: [networkTeam], deletedIds: [] },
        },
      }),
    } as NodeFieldsWithMetadata;

    // WHEN
    const [field] = getFormFieldsFromSchema({
      schema,
      currentObject,
      isDefaultBranch: true,
      withLineageMetadata: true,
    });

    // THEN
    expect(field?.defaultValue?.metadata?.own?.owners).toStrictEqual({ status: "not-set" });
  });

  it("gives the field its current owners, to show where inherited owners come from", () => {
    // GIVEN
    const ownership = {
      status: "has-owners" as const,
      origin: { from: "object" as const },
      owners: { nodes: [networkTeam], deletedIds: [] },
    };
    const currentObject = {
      description: generateNodeAttributeWithMetadata({ ownership }),
    } as NodeFieldsWithMetadata;

    // WHEN
    const [field] = getFormFieldsFromSchema({
      schema,
      currentObject,
      isDefaultBranch: true,
      withLineageMetadata: true,
    });

    // THEN
    expect(field?.lineageMetadataSettings).toStrictEqual({
      own: { ownership, lineageMetadataChoices: INHERITED_LINEAGE_METADATA_CHOICES },
    });
  });

  it("keeps the field's value next to its owners", () => {
    // GIVEN
    const currentObject = {
      description: generateNodeAttributeWithMetadata({ value: "Edge router" }),
    } as NodeFieldsWithMetadata;

    // WHEN
    const [field] = getFormFieldsFromSchema({
      schema,
      currentObject,
      isDefaultBranch: true,
      withLineageMetadata: true,
    });

    // THEN
    expect(field?.defaultValue).toMatchObject({ value: "Edge router" });
  });

  it("gives a profile's field its own metadata and what the profile gives to that field, and none to the profile's own name", () => {
    // GIVEN
    const profileSchema = generateProfileSchema({
      attributes: [
        generateAttributeSchema({ name: "profile_name", order_weight: 1000 }),
        generateAttributeSchema({ name: "description", order_weight: 2000 }),
      ],
      relationships: [],
    });
    const targetLineageMetadata = {
      object: { ownership: null, sources: { nodes: [], deletedIds: [] } },
      fields: {
        description: {
          ownership: { status: "no-owner", origin: { from: "self" } },
          sources: { nodes: [], deletedIds: [] },
        },
      },
    } satisfies TargetLineageMetadata;
    const ownership = {
      status: "has-owners" as const,
      origin: { from: "self" as const },
      owners: { nodes: [networkTeam], deletedIds: [] },
    };
    const currentObject = {
      profile_name: generateNodeAttributeWithMetadata({ value: "edge", ownership }),
      description: generateNodeAttributeWithMetadata({
        ownership,
        sources: { nodes: [], deletedIds: ["repo-old"] },
      }),
    } as NodeFieldsWithMetadata;

    // WHEN
    const [nameField, descriptionField] = getFormFieldsFromSchema({
      schema: profileSchema,
      currentObject,
      isDefaultBranch: true,
      withLineageMetadata: true,
      target: {
        schema: generateNodeSchema({
          attributes: [generateAttributeSchema({ name: "description" })],
          relationships: [],
        }),
        lineage: targetLineageMetadata,
      },
    });

    // THEN
    expect(nameField?.defaultValue).not.toHaveProperty("metadata");
    expect(nameField).not.toHaveProperty("lineageMetadataSettings");
    expect(descriptionField?.defaultValue?.metadata).toStrictEqual({
      own: {
        owners: { status: "has-owners", owners: { nodes: [networkTeam], deletedIds: [] } },
        sources: { nodes: [], deletedIds: ["repo-old"] },
      },
      target: { owners: { status: "no-owner" }, sources: { nodes: [], deletedIds: [] } },
    });
    expect(descriptionField?.lineageMetadataSettings).toStrictEqual({
      own: {
        labelPrefix: "Profile",
        ownership,
        lineageMetadataChoices: PROFILE_FIELD_LINEAGE_METADATA_CHOICES,
      },
      target: {
        labelPrefix: "Target",
        ownership: { status: "no-owner", origin: { from: "self" } },
        lineageMetadataChoices: TARGET_LINEAGE_METADATA_CHOICES,
      },
    });
  });

  it("gives both scopes to a template's field that can take its value from a pool", () => {
    // GIVEN
    const weightAttribute = generateAttributeSchema({
      name: "weight",
      kind: ATTRIBUTE_KIND.NUMBER,
    });
    const templateSchema = generateTemplateSchema({
      attributes: [weightAttribute],
      relationships: [
        generateRelationshipSchema({
          name: `weight${FROM_RESOURCE_POOL_SUFFIX}`,
          peer: "CoreNumberPool",
          cardinality: "one",
          optional: true,
        }),
      ],
    });

    // WHEN
    const [field] = getFormFieldsFromSchema({
      schema: templateSchema,
      isDefaultBranch: true,
      withLineageMetadata: true,
      target: {
        schema: generateNodeSchema({ attributes: [weightAttribute], relationships: [] }),
        lineage: undefined,
      },
    });

    // THEN
    expect(field?.pool).toBeDefined();
    expect(Object.keys(field?.lineageMetadataSettings ?? {})).toEqual(["own", "target"]);
    expect(Object.keys(field?.defaultValue?.metadata ?? {})).toEqual(["own", "target"]);
  });

  it("keeps the value a profile gives to a template's field next to both scopes", () => {
    // GIVEN
    const descriptionAttribute = generateAttributeSchema({ name: "description" });
    const templateSchema = generateTemplateSchema({
      attributes: [descriptionAttribute],
      relationships: [],
    });
    const profile = {
      id: "profile-1",
      display_label: "Edge",
      __typename: "ProfileTestDevice",
      profile_priority: { value: 1 },
      description: { value: "Edge router" },
    };

    // WHEN
    const [field] = getFormFieldsFromSchema({
      schema: templateSchema,
      profiles: [profile],
      isDefaultBranch: true,
      withLineageMetadata: true,
      target: {
        schema: generateNodeSchema({ attributes: [descriptionAttribute], relationships: [] }),
        lineage: undefined,
      },
    });

    // THEN
    expect(field?.defaultValue).toMatchObject({
      source: { type: "profile", id: "profile-1" },
      value: "Edge router",
      metadata: {
        own: { owners: { status: "not-set" } },
        target: { owners: { status: "not-set" } },
      },
    });
  });
});

describe("getFormFieldsFromSchema - metadata of a bulk edit", () => {
  it("offers each field's metadata without an initial value, since the selected objects can differ", () => {
    // GIVEN
    const schema = generateNodeSchema({
      attributes: [generateAttributeSchema({ name: "description", optional: true })],
      relationships: [],
    });

    // WHEN
    const [field] = getFormFieldsFromSchema({
      schema,
      isDefaultBranch: true,
      isBulkUpdate: true,
      withLineageMetadata: true,
    });

    // THEN
    expect(field?.defaultValue).not.toHaveProperty("metadata");
    expect(field?.lineageMetadataSettings).toStrictEqual({
      own: { ownership: null, lineageMetadataChoices: INHERITED_LINEAGE_METADATA_CHOICES },
    });
  });

  it("gives the metadata of a relationship of many peers, under its own name and label, to the field that adds peers only", () => {
    // GIVEN
    const schema = generateNodeSchema({
      attributes: [],
      relationships: [
        generateRelationshipSchema({
          name: "tags",
          label: "Tags",
          cardinality: "many",
          optional: true,
        }),
      ],
    });

    // WHEN
    const [addField, removeField] = getFormFieldsFromSchema({
      schema,
      isDefaultBranch: true,
      isBulkUpdate: true,
      withLineageMetadata: true,
    });

    // THEN
    expect(addField?.name).toBe(`${RELATIONSHIP_BULK_ADD_PREFIX}tags`);
    expect(addField?.lineageMetadataSettings).toStrictEqual({
      own: { ownership: null, lineageMetadataChoices: INHERITED_LINEAGE_METADATA_CHOICES },
    });
    expect(addField?.metadataField).toStrictEqual({ name: "tags", label: "Tags" });
    expect(removeField?.name).toBe(`${RELATIONSHIP_BULK_REMOVE_PREFIX}tags`);
    expect(removeField).not.toHaveProperty("lineageMetadataSettings");
  });

  it("offers what a profile gives only for the fields its objects have", () => {
    // GIVEN
    const descriptionAttribute = generateAttributeSchema({
      name: "description",
      order_weight: 1000,
    });
    const profileSchema = generateProfileSchema({
      attributes: [
        descriptionAttribute,
        generateAttributeSchema({ name: "notes", order_weight: 2000 }),
      ],
      relationships: [],
    });

    // WHEN
    const [descriptionField, notesField] = getFormFieldsFromSchema({
      schema: profileSchema,
      isDefaultBranch: true,
      isBulkUpdate: true,
      withLineageMetadata: true,
      target: {
        schema: generateNodeSchema({ attributes: [descriptionAttribute], relationships: [] }),
        lineage: undefined,
      },
    });

    // THEN
    expect(Object.keys(descriptionField?.lineageMetadataSettings ?? {})).toEqual(["own", "target"]);
    expect(Object.keys(notesField?.lineageMetadataSettings ?? {})).toEqual(["own"]);
    expect(descriptionField?.defaultValue).not.toHaveProperty("metadata");
  });
});
