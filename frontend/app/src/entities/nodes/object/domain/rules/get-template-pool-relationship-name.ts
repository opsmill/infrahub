import { FROM_RESOURCE_POOL_SUFFIX } from "@/entities/resource-manager/domain/model/pool";
import type { ModelSchema } from "@/entities/schema/domain/model/schema";

interface GetTemplatePoolRelationshipNameParams {
  schema: ModelSchema;
  fieldName: string;
}

export function getTemplatePoolRelationshipName({
  schema,
  fieldName,
}: GetTemplatePoolRelationshipNameParams): string | undefined {
  const name = `${fieldName}${FROM_RESOURCE_POOL_SUFFIX}`;
  return schema.relationships?.some((relationship) => relationship.name === name)
    ? name
    : undefined;
}
