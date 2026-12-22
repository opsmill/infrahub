import * as R from "remeda";

import type { BranchStatus } from "@/shared/api/graphql/generated/types";
import {
  DEFAULT_FORM_FIELD_VALUE,
  RELATIONSHIP_BULK_ADD_PREFIX,
  RELATIONSHIP_BULK_REMOVE_PREFIX,
} from "@/shared/components/form/constants";
import type { ProfileData } from "@/shared/components/form/object-form";
import type { DynamicFieldProps, FormMetadataField } from "@/shared/components/form/type";
import type { FormContextType } from "@/shared/components/form/utils/form-context";
import {
  type FieldLineageMetadataScopes,
  type FormTarget,
  getFieldLineageMetadataScopes,
} from "@/shared/components/form/utils/get-field-lineage-metadata-scopes";
import { getLineageMetadataDefaultValue } from "@/shared/components/form/utils/get-lineage-metadata-default-value";
import { getFormFieldFromAttribute } from "@/shared/components/form/utils/getFormFieldFromAttribute";
import { getFormFieldFromRelationship } from "@/shared/components/form/utils/getFormFieldFromRelationship";
import { sortByOrderWeight } from "@/shared/utils/common";

import type { AttributeType } from "@/entities/nodes/getObjectItemDisplayValue";
import type { NodeFieldsWithMetadata, NodeObject } from "@/entities/nodes/object/domain/model/node";
import { getRelationshipsForForm } from "@/entities/nodes/object/domain/rules/get-relationships-for-form";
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
  currentObject?: NodeFieldsWithMetadata;
  objectTemplate?: NodeObject | null;
  isDefaultBranch: boolean;
  branchStatus?: BranchStatus;
  isFilterForm?: boolean;
  pools?: Array<NumberPool>;
  isUpdate?: boolean;
  isBulkUpdate?: boolean;
  withLineageMetadata?: boolean;
  target?: FormTarget;
}

export const getFormFieldsFromSchema = ({
  schema,
  profiles,
  currentObject,
  objectTemplate,
  isDefaultBranch,
  branchStatus,
  isFilterForm,
  pools,
  isUpdate,
  isBulkUpdate,
  withLineageMetadata = false,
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
            branchStatus,
            type: "relationship-add",
            name: `${RELATIONSHIP_BULK_ADD_PREFIX}${field.name}`,
            relationshipSchema: field,
            objectData: currentObject,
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
            branchStatus,
            type: "relationship-remove",
            name: `${RELATIONSHIP_BULK_REMOVE_PREFIX}${field.name}`,
            relationshipSchema: field,
            objectData: currentObject,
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
          branchStatus,
          relationshipSchema: field,
          objectData: currentObject,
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
        branchStatus,
        attributeSchema: field,
        currentObject: currentObject as Record<string, AttributeType> | undefined,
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

  if (!withLineageMetadata) return fields;

  return fields.map((field) => {
    const metadataField = metadataFieldOf(field);
    if (!metadataField) return field;

    return withFieldMetadata({
      field,
      metadataField,
      scopes: getFieldLineageMetadataScopes({
        schema,
        fieldName: metadataField.name,
        currentObject,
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
  scopes: FieldLineageMetadataScopes;
  isBulkUpdate: boolean;
}

function withFieldMetadata({
  field,
  metadataField,
  scopes,
  isBulkUpdate,
}: WithFieldMetadataParams): DynamicFieldProps {
  if (R.isEmpty(scopes)) return field;

  const lineageMetadataSettings = R.mapValues(
    scopes,
    ({ labelPrefix, lineage, lineageMetadataChoices }) => ({
      ...(labelPrefix && { labelPrefix }),
      ownership: lineage?.ownership ?? null,
      lineageMetadataChoices,
    })
  );

  if (isBulkUpdate) return { ...field, lineageMetadataSettings, metadataField };

  return {
    ...field,
    defaultValue: {
      ...(field.defaultValue ?? DEFAULT_FORM_FIELD_VALUE),
      metadata: R.mapValues(scopes, ({ lineage }) => getLineageMetadataDefaultValue(lineage)),
    },
    lineageMetadataSettings,
    metadataField,
  } as DynamicFieldProps;
}
