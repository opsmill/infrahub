import type { FieldMetadataGroupId } from "@/shared/components/form/type";

import type { NodeFieldsWithMetadata } from "@/entities/nodes/object/domain/model/node";
import type {
  DataLineage,
  TargetLineage,
} from "@/entities/nodes/object/domain/model/node-metadata";
import {
  GIVEN_METADATA_CHOICES,
  INHERITED_METADATA_CHOICES,
  type MetadataChoices,
} from "@/entities/nodes/object/ui/metadata/metadata-choices";
import type { ModelSchema } from "@/entities/schema/domain/model/schema";
import { isFieldSetOnObjects } from "@/entities/schema/domain/rules/is-field-set-on-objects";
import { isProfileOrTemplateSchema } from "@/entities/schema/domain/rules/is-profile-or-template-schema";

export interface FormTarget {
  schema: ModelSchema | null;
  lineage: TargetLineage | null | undefined;
}

interface FieldMetadataGroup {
  lineage: DataLineage | undefined;
  metadataChoices: MetadataChoices;
}

export type FieldMetadataGroups = Partial<Record<FieldMetadataGroupId, FieldMetadataGroup>>;

interface GetFieldMetadataGroupsParams {
  schema: ModelSchema;
  fieldName: string;
  initialObject?: NodeFieldsWithMetadata;
  target?: FormTarget;
}

export function getFieldMetadataGroups({
  schema,
  fieldName,
  initialObject,
  target,
}: GetFieldMetadataGroupsParams): FieldMetadataGroups {
  if (!isProfileOrTemplateSchema(schema)) {
    return {
      own: {
        lineage: getFieldLineage({ initialObject, fieldName }),
        metadataChoices: INHERITED_METADATA_CHOICES,
      },
    };
  }

  const objectSchema = target?.schema;
  if (!objectSchema || !isFieldSetOnObjects({ schema, objectSchema, fieldName })) return {};

  return {
    target: {
      lineage: target.lineage?.fields[fieldName],
      metadataChoices: GIVEN_METADATA_CHOICES,
    },
  };
}

interface GetFieldLineageParams {
  initialObject?: NodeFieldsWithMetadata;
  fieldName: string;
}

function getFieldLineage({ initialObject, fieldName }: GetFieldLineageParams) {
  const fieldData = initialObject?.[fieldName];
  return isDataLineage(fieldData) ? fieldData : undefined;
}

function isDataLineage(fieldData: unknown): fieldData is DataLineage {
  return (
    typeof fieldData === "object" &&
    fieldData !== null &&
    "ownership" in fieldData &&
    "sources" in fieldData
  );
}
