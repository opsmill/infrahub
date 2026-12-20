import {
  DEFAULT_FORM_FIELD_VALUE,
  RELATIONSHIP_BULK_ADD_PREFIX,
  RELATIONSHIP_BULK_REMOVE_PREFIX,
} from "@/shared/components/form/constants";
import type { ProfileData } from "@/shared/components/form/object-form";
import type { DynamicFieldProps } from "@/shared/components/form/type";
import type { FormContextType } from "@/shared/components/form/utils/form-context";
import { getFormFieldFromAttribute } from "@/shared/components/form/utils/getFormFieldFromAttribute";
import { getFormFieldFromRelationship } from "@/shared/components/form/utils/getFormFieldFromRelationship";
import { getMetadataDefaultValue } from "@/shared/components/form/utils/getMetadataDefaultValue";
import { getRelationshipsForForm } from "@/shared/components/form/utils/getRelationshipsForForm";
import { sortByOrderWeight } from "@/shared/utils/common";

import type { AttributeType } from "@/entities/nodes/getObjectItemDisplayValue";
import type { NodeFieldsWithMetadata, NodeObject } from "@/entities/nodes/object/domain/model/node";
import type {
  DataLineage,
  TargetLineage,
} from "@/entities/nodes/object/domain/model/node-metadata";
import type { NumberPool } from "@/entities/resource-manager/domain/model/number-pool";
import { FROM_RESOURCE_POOL_SUFFIX } from "@/entities/resource-manager/domain/model/pool";
import type {
  AttributeSchema,
  ModelSchema,
  RelationshipSchema,
} from "@/entities/schema/domain/model/schema";
import { isFieldSetOnObjects } from "@/entities/schema/domain/rules/is-field-set-on-objects";
import { isProfileOrTemplateSchema } from "@/entities/schema/domain/rules/is-profile-or-template-schema";
import { isRelationshipSchema } from "@/entities/schema/domain/rules/is-relationship-schema";

interface GetFormFieldsFromSchema extends FormContextType {
  schema: ModelSchema;
  profiles?: Array<ProfileData>;
  initialObject?: NodeFieldsWithMetadata;
  objectTemplate?: NodeObject | null;
  isDefaultBranch: boolean;
  isFilterForm?: boolean;
  pools?: Array<NumberPool>;
  isUpdate?: boolean;
  isBulkUpdate?: boolean;
  withMetadata?: boolean;
  target?: FormTarget;
}

interface FormTarget {
  schema: ModelSchema | null;
  lineage: TargetLineage | null | undefined;
}

export const getFormFieldsFromSchema = ({
  schema,
  profiles,
  initialObject,
  objectTemplate,
  isDefaultBranch,
  isFilterForm,
  pools,
  isUpdate,
  isBulkUpdate,
  withMetadata = false,
  target,
  parentSchema,
  parentData,
}: GetFormFieldsFromSchema): Array<DynamicFieldProps> => {
  const attributes = (schema.attributes ?? []).filter(
    (attribute) => !isBulkUpdate || !attribute.unique
  );
  const relationships = getRelationshipsForForm(schema, isUpdate || isBulkUpdate).filter(
    (relationship) => !relationship.name.endsWith(FROM_RESOURCE_POOL_SUFFIX) // required in data but field is not visible
  );
  const unorderedFields: Array<AttributeSchema | RelationshipSchema> = [
    ...attributes,
    ...relationships,
  ].filter((field) => !field.read_only);
  const orderedFields = sortByOrderWeight(unorderedFields);

  const fields = orderedFields.reduce((acc: Array<DynamicFieldProps>, field) => {
    if (isRelationshipSchema(field)) {
      if (isBulkUpdate && field.cardinality === "many") {
        return [
          ...acc,
          getFormFieldFromRelationship({
            isDefaultBranch,
            type: "relationship-add",
            name: `${RELATIONSHIP_BULK_ADD_PREFIX}${field.name}`,
            relationshipSchema: field,
            objectData: initialObject,
            objectTemplate,
            profiles,
            isFilterForm: !!isFilterForm,
            isBulkUpdate,
            schema,
            parentSchema,
            parentData,
          }),
          getFormFieldFromRelationship({
            isDefaultBranch,
            type: "relationship-remove",
            name: `${RELATIONSHIP_BULK_REMOVE_PREFIX}${field.name}`,
            relationshipSchema: field,
            objectData: initialObject,
            objectTemplate,
            profiles,
            isFilterForm: !!isFilterForm,
            isBulkUpdate,
            schema,
            parentSchema,
            parentData,
          }),
        ];
      }

      return [
        ...acc,
        getFormFieldFromRelationship({
          isDefaultBranch,
          relationshipSchema: field,
          objectData: initialObject,
          objectTemplate,
          profiles,
          isFilterForm: !!isFilterForm,
          isBulkUpdate: !!isBulkUpdate,
          schema,
          parentSchema,
          parentData,
        }),
      ];
    }

    return [
      ...acc,
      getFormFieldFromAttribute({
        isDefaultBranch,
        attributeSchema: field,
        currentObject: initialObject as Record<string, AttributeType> | undefined,
        objectTemplate,
        isFilterForm: !!isFilterForm,
        isBulkUpdate: !!isBulkUpdate,
        isUpdate: !!isUpdate,
        schema,
        pools,
        profiles,
      }),
    ];
  }, []);

  if (!withMetadata) return fields;

  return fields.map((field) => {
    if (!isProfileOrTemplateSchema(schema)) {
      return withFieldMetadata({
        field,
        lineage: getFieldLineage({ initialObject, fieldName: field.name }),
      });
    }

    const objectSchema = target?.schema;
    if (!objectSchema || !isFieldSetOnObjects({ schema, objectSchema, fieldName: field.name })) {
      return field;
    }

    return withFieldMetadata({ field, lineage: target?.lineage?.fields[field.name] });
  });
};

interface GetFieldLineageParams {
  initialObject?: NodeFieldsWithMetadata;
  fieldName: string;
}

function getFieldLineage({ initialObject, fieldName }: GetFieldLineageParams) {
  const fieldData = initialObject?.[fieldName];
  return isDataLineage(fieldData) ? fieldData : undefined;
}

interface WithFieldMetadataParams {
  field: DynamicFieldProps;
  lineage: DataLineage | undefined;
}

function withFieldMetadata({ field, lineage }: WithFieldMetadataParams): DynamicFieldProps {
  return {
    ...field,
    defaultValue: {
      ...(field.defaultValue ?? DEFAULT_FORM_FIELD_VALUE),
      metadata: getMetadataDefaultValue(lineage),
    },
    metadataSettings: { ownership: lineage?.ownership ?? null },
  } as DynamicFieldProps;
}

function isDataLineage(fieldData: unknown): fieldData is DataLineage {
  return (
    typeof fieldData === "object" &&
    fieldData !== null &&
    "ownership" in fieldData &&
    "sources" in fieldData
  );
}
