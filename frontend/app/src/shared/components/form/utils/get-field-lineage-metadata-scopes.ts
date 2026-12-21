import type { LineageMetadataChoices, LineageMetadataScope } from "@/shared/components/form/type";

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
import type { ModelSchema } from "@/entities/schema/domain/model/schema";
import { isFieldSetOnObjects } from "@/entities/schema/domain/rules/is-field-set-on-objects";
import { isProfileOrTemplateOwnAttribute } from "@/entities/schema/domain/rules/is-profile-or-template-own-attribute";
import { isProfileOrTemplateSchema } from "@/entities/schema/domain/rules/is-profile-or-template-schema";
import { isProfileSchema } from "@/entities/schema/domain/rules/is-profile-schema";

const PROFILE_LABEL_PREFIX = "Profile";
const TEMPLATE_LABEL_PREFIX = "Template";
const TARGET_LABEL_PREFIX = "Target";

export interface FormTarget {
  schema: ModelSchema | null;
  lineage: TargetLineageMetadata | null | undefined;
}

interface FieldLineageMetadataScope {
  labelPrefix?: string;
  lineage: LineageMetadata | undefined;
  lineageMetadataChoices: LineageMetadataChoices;
}

export type FieldLineageMetadataScopes = Partial<
  Record<LineageMetadataScope, FieldLineageMetadataScope>
>;

interface GetFieldLineageMetadataScopesParams {
  schema: ModelSchema;
  fieldName: string;
  currentObject?: NodeFieldsWithMetadata;
  target?: FormTarget;
}

export function getFieldLineageMetadataScopes({
  schema,
  fieldName,
  currentObject,
  target,
}: GetFieldLineageMetadataScopesParams): FieldLineageMetadataScopes {
  const ownLineageMetadata = getFieldLineageMetadata({ currentObject, fieldName });

  if (!isProfileOrTemplateSchema(schema)) {
    return {
      own: {
        lineage: ownLineageMetadata,
        lineageMetadataChoices: INHERITED_LINEAGE_METADATA_CHOICES,
      },
    };
  }

  if (isProfileOrTemplateOwnAttribute({ schema, fieldName })) return {};

  const own: FieldLineageMetadataScope = isProfileSchema(schema)
    ? {
        labelPrefix: PROFILE_LABEL_PREFIX,
        lineage: ownLineageMetadata,
        lineageMetadataChoices: PROFILE_FIELD_LINEAGE_METADATA_CHOICES,
      }
    : {
        labelPrefix: TEMPLATE_LABEL_PREFIX,
        lineage: ownLineageMetadata,
        lineageMetadataChoices: TEMPLATE_FIELD_LINEAGE_METADATA_CHOICES,
      };

  const objectSchema = target?.schema;
  if (!objectSchema || !isFieldSetOnObjects({ schema, objectSchema, fieldName })) return { own };

  return {
    own,
    target: {
      labelPrefix: TARGET_LABEL_PREFIX,
      lineage: target.lineage?.fields[fieldName],
      lineageMetadataChoices: TARGET_LINEAGE_METADATA_CHOICES,
    },
  };
}

interface GetFieldLineageMetadataParams {
  currentObject?: NodeFieldsWithMetadata;
  fieldName: string;
}

function getFieldLineageMetadata({ currentObject, fieldName }: GetFieldLineageMetadataParams) {
  const fieldData = currentObject?.[fieldName];
  return isLineageMetadata(fieldData) ? fieldData : undefined;
}

function isLineageMetadata(fieldData: unknown): fieldData is LineageMetadata {
  return (
    typeof fieldData === "object" &&
    fieldData !== null &&
    "ownership" in fieldData &&
    "sources" in fieldData
  );
}
