import type React from "react";

import { sortByOrderWeight } from "@/shared/utils/common";

import type {
  NodeAttributeWithMetadata,
  NodeObjectWithMetadata,
  NodeRelationshipOneWithMetadata,
} from "@/entities/nodes/object/domain/model/node";
import { getAttributesVisibleInDetailedView } from "@/entities/nodes/object/domain/rules/get-attributes-visible-in-detailed-view";
import { isRelationshipVisibleInSummary } from "@/entities/nodes/object/domain/rules/is-relationship-visible-in-summary";
import { resolveRelationshipData } from "@/entities/nodes/object/domain/rules/resolve-relationship-data";
import { FieldWriteRestriction } from "@/entities/nodes/object/ui/metadata/field-write-restriction";
import { ObjectAttributeRow } from "@/entities/nodes/object/ui/object-details/object-data-display/object-attribute-row";
import { ObjectRelationshipRow } from "@/entities/nodes/object/ui/object-details/object-data-display/object-relationship-row";
import { useObjectWriteRestriction } from "@/entities/permission/ui/use-object-write-restriction";
import { FROM_RESOURCE_POOL_SUFFIX } from "@/entities/resource-manager/domain/model/pool";
import type {
  AttributeSchema,
  ModelSchema,
  RelationshipSchema,
} from "@/entities/schema/domain/model/schema";
import { isRelationshipSchema } from "@/entities/schema/domain/rules/is-relationship-schema";

export type RenderFieldDetails = (
  fieldSchema: AttributeSchema | RelationshipSchema
) => React.ReactNode;

interface ObjectDataDisplayProps {
  objectSchema: ModelSchema;
  objectData: NodeObjectWithMetadata;
  showExtra?: boolean;
  excludeRelationships?: string[];
  /** Returns what a field shows under its value. */
  renderFieldDetails?: RenderFieldDetails;
}

export function ObjectDataDisplay({
  objectSchema,
  objectData,
  showExtra = false,
  excludeRelationships,
  renderFieldDetails,
}: ObjectDataDisplayProps) {
  const { reason: restriction } = useObjectWriteRestriction();
  const attributes = getAttributesVisibleInDetailedView(objectSchema.attributes ?? []);
  const relationships = getRelationshipsVisibleInDataDisplay(
    objectSchema.relationships ?? [],
    excludeRelationships
  );
  const allFields = sortByOrderWeight([...attributes, ...relationships]);
  const fields = showExtra ? allFields : allFields.filter((field) => field.display !== "extra");

  return (
    <FieldWriteRestriction value={restriction}>
      <div className="divide-y">
        {fields.map((field) => {
          const fieldName = field.name;
          const fieldData = objectData[fieldName];
          if (!fieldData) return null;

          const details = renderFieldDetails?.(field);

          if (isRelationshipSchema(field)) {
            const resolved = resolveRelationshipData({
              relationshipSchema: field,
              objectSchema,
              objectData,
            });

            return (
              <ObjectRelationshipRow
                key={fieldName}
                {...resolved}
                objectData={objectData}
                details={details}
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
                details={details}
              />
            );
          }

          return (
            <ObjectAttributeRow
              key={fieldName}
              attributeSchema={field}
              attributeData={fieldData as NodeAttributeWithMetadata}
              objectData={objectData}
              details={details}
            />
          );
        })}
      </div>
    </FieldWriteRestriction>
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
