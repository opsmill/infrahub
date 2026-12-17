import { FROM_RESOURCE_POOL_SUFFIX } from "@/shared/components/form/constants";
import { sortByOrderWeight } from "@/shared/utils/common";

import type {
  NodeAttributeWithMetadata,
  NodeObjectWithMetadata,
  NodeRelationshipOneWithMetadata,
} from "@/entities/nodes/object/domain/model/node";
import { getAttributesVisibleInDetailedView } from "@/entities/nodes/object/domain/rules/get-attributes-visible-in-detailed-view";
import { isRelationshipVisibleInSummary } from "@/entities/nodes/object/domain/rules/is-relationship-visible-in-summary";
import { resolveRelationshipData } from "@/entities/nodes/object/domain/rules/resolve-relationship-data";
import { ObjectAttributeRow } from "@/entities/nodes/object/ui/object-details/object-data-display/object-attribute-row";
import { ObjectRelationshipRow } from "@/entities/nodes/object/ui/object-details/object-data-display/object-relationship-row";
import type { Permission } from "@/entities/permission/domain/model/permission";
import type { ModelSchema, RelationshipSchema } from "@/entities/schema/domain/model/schema";
import { isRelationshipSchema } from "@/entities/schema/domain/rules/is-relationship-schema";

interface ObjectDataDisplayProps {
  objectSchema: ModelSchema;
  objectData: NodeObjectWithMetadata;
  permission: Permission;
  showExtra?: boolean;
  excludeRelationships?: string[];
}

export function ObjectDataDisplay({
  objectSchema,
  objectData,
  permission,
  showExtra = false,
  excludeRelationships,
}: ObjectDataDisplayProps) {
  const attributes = getAttributesVisibleInDetailedView(objectSchema.attributes ?? []);
  const relationships = getRelationshipsVisibleInDataDisplay(
    objectSchema.relationships ?? [],
    excludeRelationships
  );
  const allFields = sortByOrderWeight([...attributes, ...relationships]);
  const fields = showExtra ? allFields : allFields.filter((field) => field.display !== "extra");

  return (
    <div className="divide-y">
      {fields.map((field) => {
        const fieldName = field.name;
        const fieldData = objectData[fieldName];
        if (!fieldData) return null;

        if (isRelationshipSchema(field)) {
          const relationshipData = resolveRelationshipData({
            relationshipName: fieldName,
            objectSchema,
            objectData,
          });

          return (
            <ObjectRelationshipRow
              key={fieldName}
              relationshipSchema={field}
              relationshipData={relationshipData}
              objectData={objectData}
              permission={permission}
            />
          );
        }

        const fromResourcePoolRelationshipName = fieldName + FROM_RESOURCE_POOL_SUFFIX;
        const fromResourcePoolRelationship = objectSchema.relationships?.find(
          (relationship) => relationship.name === fromResourcePoolRelationshipName
        );
        const poolRelData = objectData[fromResourcePoolRelationshipName] as
          | NodeRelationshipOneWithMetadata
          | undefined;

        if (fromResourcePoolRelationship && poolRelData?.node) {
          return (
            <ObjectRelationshipRow
              key={fieldName}
              relationshipSchema={{ ...fromResourcePoolRelationship, label: field.label }}
              relationshipData={poolRelData}
              objectData={objectData}
              permission={permission}
            />
          );
        }

        return (
          <ObjectAttributeRow
            key={fieldName}
            attributeSchema={field}
            attributeData={fieldData as NodeAttributeWithMetadata}
            objectData={objectData}
            permission={permission}
          />
        );
      })}
    </div>
  );
}

function getRelationshipsVisibleInDataDisplay(
  relationships: RelationshipSchema[],
  excludeRelationships?: string[]
): RelationshipSchema[] {
  return relationships.filter(
    (rel) =>
      isRelationshipVisibleInSummary(rel) &&
      (!excludeRelationships || !excludeRelationships.includes(rel.name))
  );
}
