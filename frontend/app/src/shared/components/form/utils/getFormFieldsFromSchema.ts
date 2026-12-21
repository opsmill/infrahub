import * as R from "remeda";

import {
  DEFAULT_FORM_FIELD_VALUE,
  RELATIONSHIP_BULK_ADD_PREFIX,
  RELATIONSHIP_BULK_REMOVE_PREFIX,
} from "@/shared/components/form/constants";
import type { ProfileData } from "@/shared/components/form/object-form";
import type { DynamicFieldProps, FormMetadataField } from "@/shared/components/form/type";
import type { FormContextType } from "@/shared/components/form/utils/form-context";
import {
  type FieldMetadataGroups,
  type FormTarget,
  getFieldMetadataGroups,
} from "@/shared/components/form/utils/get-field-metadata-groups";
import { getFormFieldFromAttribute } from "@/shared/components/form/utils/getFormFieldFromAttribute";
import { getFormFieldFromRelationship } from "@/shared/components/form/utils/getFormFieldFromRelationship";
import { getMetadataDefaultValue } from "@/shared/components/form/utils/getMetadataDefaultValue";
import { getRelationshipsForForm } from "@/shared/components/form/utils/getRelationshipsForForm";
import { sortByOrderWeight } from "@/shared/utils/common";

import type { AttributeType } from "@/entities/nodes/getObjectItemDisplayValue";
import type { NodeFieldsWithMetadata, NodeObject } from "@/entities/nodes/object/domain/model/node";
import type { NumberPool } from "@/entities/resource-manager/domain/model/number-pool";
import { FROM_RESOURCE_POOL_SUFFIX } from "@/entities/resource-manager/domain/model/pool";
import type {
  AttributeSchema,
  ModelSchema,
  RelationshipSchema,
} from "@/entities/schema/domain/model/schema";
import { getRelationshipLabel } from "@/entities/schema/domain/rules/get-relationship-label";
import { isRelationshipSchema } from "@/entities/schema/domain/rules/is-relationship-schema";
import { getSchema } from "@/entities/schema/domain/use-cases/get-schema";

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
    const metadataField = metadataFieldOf(field);
    if (!metadataField) return field;

    return withFieldMetadata({
      field,
      metadataField,
      groups: getFieldMetadataGroups({
        schema,
        fieldName: metadataField.name,
        initialObject,
        target,
      }),
      isBulkUpdate: !!isBulkUpdate,
    });
  });
};

function metadataFieldOf(field: DynamicFieldProps): FormMetadataField | null {
  switch (field.type) {
    case "relationship-add": {
      const { schema: peerSchema } = getSchema(field.relationship.peer);
      return {
        name: field.relationship.name,
        label: getRelationshipLabel(field.relationship, peerSchema),
      };
    }
    case "relationship-remove":
      return null;
    default:
      return { name: field.name, label: field.label ?? field.name };
  }
}

interface WithFieldMetadataParams {
  field: DynamicFieldProps;
  metadataField: FormMetadataField;
  groups: FieldMetadataGroups;
  isBulkUpdate: boolean;
}

function withFieldMetadata({
  field,
  metadataField,
  groups,
  isBulkUpdate,
}: WithFieldMetadataParams): DynamicFieldProps {
  if (R.isEmpty(groups)) return field;

  const metadataSettings = R.mapValues(groups, ({ labelPrefix, lineage, metadataChoices }) => ({
    ...(labelPrefix && { labelPrefix }),
    ownership: lineage?.ownership ?? null,
    metadataChoices,
  }));

  if (isBulkUpdate) return { ...field, metadataSettings, metadataField };

  return {
    ...field,
    defaultValue: {
      ...(field.defaultValue ?? DEFAULT_FORM_FIELD_VALUE),
      metadata: R.mapValues(groups, ({ lineage }) => getMetadataDefaultValue(lineage)),
    },
    metadataSettings,
    metadataField,
  } as DynamicFieldProps;
}
