import type {
  NodeObject,
  NodeRelationshipWithMetadata,
} from "@/entities/nodes/object/domain/model/node";
import { isNodeRelationshipOne } from "@/entities/nodes/object/domain/rules/is-node-relationship-one";
import { FROM_RESOURCE_POOL_SUFFIX } from "@/entities/resource-manager/domain/model/pool";
import type { ModelSchema, RelationshipSchema } from "@/entities/schema/domain/model/schema";
import { isTemplateSchema } from "@/entities/schema/domain/rules/is-template-schema";

export function resolveRelationshipData({
  objectSchema,
  objectData,
  relationshipSchema,
}: {
  objectSchema: ModelSchema;
  objectData: NodeObject;
  relationshipSchema: RelationshipSchema;
}) {
  const relationshipName = relationshipSchema.name;
  const relationshipData = objectData[relationshipName] as NodeRelationshipWithMetadata;

  if (
    isTemplateSchema(objectSchema) &&
    isNodeRelationshipOne(relationshipData) &&
    !relationshipData.node
  ) {
    const name = relationshipName + FROM_RESOURCE_POOL_SUFFIX;
    const poolData = objectData[name];
    if (isNodeRelationshipOne(poolData) && poolData.node) {
      const poolSchema = objectSchema.relationships?.find((rel) => rel.name === name);
      if (poolSchema)
        return {
          relationshipSchema: { ...poolSchema, label: relationshipSchema.label },
          relationshipData: poolData as NodeRelationshipWithMetadata,
        };
    }
  }

  return { relationshipSchema, relationshipData };
}
