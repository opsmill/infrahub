import { describe, expect, it } from "vitest";

import type {
  NodeObject,
  NodeRelationshipManyWithMetadata,
  NodeRelationshipOneWithMetadata,
} from "@/entities/nodes/object/domain/model/node";
import { resolveRelationshipData } from "@/entities/nodes/object/domain/rules/resolve-relationship-data";
import type { ModelSchema } from "@/entities/schema/domain/model/schema";

import { generateFieldMetadata } from "../../../../../../tests/fake/node";
import { generateRelationshipSchema } from "../../../../../../tests/fake/schema";

const metadata = {
  updated_at: null,
  source: null,
  owner: null,
};

const nonTemplateSchema = { namespace: "Infra" } as ModelSchema;
const relationshipSchema = generateRelationshipSchema({ name: "role", label: "Role" });
const poolSchema = generateRelationshipSchema({
  name: "role_from_resource_pool",
  label: "Role pool",
});
const templateSchema = { namespace: "Template", relationships: [poolSchema] } as ModelSchema;

describe("resolveRelationshipData", () => {
  it("should return the relationship data as-is for non-template schemas", () => {
    // GIVEN
    const relationshipData: NodeRelationshipOneWithMetadata = {
      node: { id: "1", hfid: null, display_label: "Device A", __typename: "InfraDevice" },
      properties: metadata,
      ...generateFieldMetadata(),
    };
    const objectData = {
      id: "obj-1",
      __typename: "InfraDevice",
      display_label: "Device A",
      role: relationshipData,
    } as NodeObject;

    // WHEN
    const result = resolveRelationshipData({
      objectSchema: nonTemplateSchema,
      objectData,
      relationshipSchema,
    });

    // THEN
    expect(result.relationshipData).toBe(relationshipData);
  });

  it("should return the relationship data as-is when the node is present on a template", () => {
    // GIVEN
    const relationshipData: NodeRelationshipOneWithMetadata = {
      node: { id: "1", hfid: null, display_label: "Device A", __typename: "InfraDevice" },
      properties: metadata,
      ...generateFieldMetadata(),
    };
    const objectData = {
      id: "obj-1",
      __typename: "TemplateDevice",
      display_label: "Template A",
      role: relationshipData,
    } as NodeObject;

    // WHEN
    const result = resolveRelationshipData({
      objectSchema: templateSchema,
      objectData,
      relationshipSchema,
    });

    // THEN
    expect(result.relationshipData).toBe(relationshipData);
  });

  it("should return pool data when template relationship-one has no node and pool data exists", () => {
    // GIVEN
    const relationshipData: NodeRelationshipOneWithMetadata = {
      node: null,
      properties: metadata,
      ...generateFieldMetadata(),
    };
    const poolData: NodeRelationshipOneWithMetadata = {
      node: { id: "pool-1", hfid: null, display_label: "Pool A", __typename: "CoreIPAddressPool" },
      properties: metadata,
      ...generateFieldMetadata(),
    };
    const objectData = {
      id: "obj-1",
      __typename: "TemplateDevice",
      display_label: "Template A",
      role: relationshipData,
      role_from_resource_pool: poolData,
    } as NodeObject;

    // WHEN
    const result = resolveRelationshipData({
      objectSchema: templateSchema,
      objectData,
      relationshipSchema,
    });

    // THEN
    expect(result.relationshipData).toBe(poolData);
    expect(result.relationshipSchema).toMatchObject({
      name: poolSchema.name,
      label: relationshipSchema.label,
    });
  });

  it.each([undefined, { node: null }])(
    "keeps the original relationship when its pool is empty (%j)",
    (pool) => {
      // GIVEN
      const relationshipData: NodeRelationshipOneWithMetadata = {
        node: null,
        properties: metadata,
        ...generateFieldMetadata(),
      };
      const objectData = {
        id: "obj-1",
        __typename: "TemplateDevice",
        display_label: "Template A",
        role_from_resource_pool: pool,
        role: relationshipData,
      } as NodeObject;

      // WHEN
      const result = resolveRelationshipData({
        objectSchema: templateSchema,
        objectData,
        relationshipSchema,
      });

      // THEN
      expect(result.relationshipData).toBe(relationshipData);
    }
  );

  it("should return original data for many-relationships even on templates", () => {
    // GIVEN
    const relationshipData: NodeRelationshipManyWithMetadata = {
      edges: [
        {
          node: { id: "1", hfid: null, display_label: "Tag A", __typename: "BuiltinTag" },
          properties: metadata,
        },
      ],
      ...generateFieldMetadata(),
    };
    const objectData = {
      id: "obj-1",
      __typename: "TemplateDevice",
      display_label: "Template A",
      tags: relationshipData,
    } as NodeObject;

    // WHEN
    const result = resolveRelationshipData({
      objectSchema: templateSchema,
      objectData,
      relationshipSchema: generateRelationshipSchema({ name: "tags", cardinality: "many" }),
    });

    // THEN
    expect(result.relationshipData).toBe(relationshipData);
  });
});
