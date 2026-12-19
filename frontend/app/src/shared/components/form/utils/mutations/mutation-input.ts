import * as R from "remeda";

import type {
  DynamicFieldProps,
  FormFieldPool,
  FormFieldValue,
  RelationshipValueFromPool,
} from "@/shared/components/form/type";
import {
  isFormFieldValueFromPool,
  isFormFieldValueFromTemplate,
} from "@/shared/components/form/type";
import {
  buildFromPoolPayload,
  buildNumberPoolMutationValue,
} from "@/shared/components/form/utils/mutations/buildFromPoolMutationValue";
import { getAllocatedKind } from "@/shared/components/form/utils/updateFormFieldValue";

import type { NodeCore } from "@/entities/nodes/object/domain/model/node";
import { NUMBER_POOL_KIND } from "@/entities/resource-manager/domain/model/pool";
import type {
  AttributeSchema,
  ModelSchema,
  RelationshipSchema,
} from "@/entities/schema/domain/model/schema";

export interface MutationField {
  name: string;
  type: DynamicFieldProps["type"] | AttributeSchema["kind"];
  defaultValue?: FormFieldValue | null;
  pool?: FormFieldPool;
  relationship?: RelationshipSchema;
}

type MutationInput = Record<string, unknown>;

interface CreateMutationInputParams {
  fields: Array<MutationField>;
  formData: Record<string, FormFieldValue>;
  objectTemplateId?: string;
}

export function createMutationInput({
  fields,
  formData,
  objectTemplateId,
}: CreateMutationInputParams): MutationInput {
  const initialInput = objectTemplateId ? { object_template: { id: objectTemplateId } } : {};

  return fields.reduce<MutationInput>((input, field) => {
    const fieldData = formData[field.name];

    if (!fieldData || isFormFieldValueFromTemplate(fieldData)) {
      return input;
    }

    if (isFormFieldValueFromPool(fieldData)) {
      if (fieldData.source.fromTemplate) {
        return input;
      }
      return { ...input, ...poolInput({ field, fieldData }) };
    }

    if (fieldData.source?.type !== "user") {
      return input;
    }

    // A new object has no peers to remove.
    if (isRelationshipField(field) && isEmptyRelationshipValue(fieldData.value)) {
      return input;
    }

    return { ...input, [field.name]: userValueInput({ field, value: fieldData.value }) };
  }, initialInput);
}

interface UpdateMutationInputParams {
  fields: Array<MutationField>;
  formData: Record<string, FormFieldValue>;
}

export function updateMutationInput({
  fields,
  formData,
}: UpdateMutationInputParams): MutationInput {
  return fields.reduce<MutationInput>((input, field) => {
    const fieldData = formData[field.name];
    const defaultValue = field.defaultValue;

    if (!fieldData || (defaultValue && R.isDeepEqual(fieldData, defaultValue))) {
      return input;
    }

    if (defaultValue && isSamePoolAllocation({ field, fieldData, defaultValue })) {
      return input;
    }

    const fromPoolField = field.pool?.fromPoolRelationshipName;
    const detachFromPool =
      field.type === "Number" && !fromPoolField && defaultValue?.source?.type === "pool"
        ? { from_pool: null }
        : {};

    if (isFormFieldValueFromPool(fieldData)) {
      if (fromPoolField && isPoolAllocation(fieldData.value)) {
        // The field and its `_from_resource_pool` relationship are exclusive, so the field is cleared.
        const clearedField = isRelationshipField(field) ? null : { value: null };
        return {
          ...input,
          [field.name]: clearedField,
          [fromPoolField]: { id: fieldData.value.from_pool.id },
        };
      }
      return { ...input, ...poolInput({ field, fieldData }) };
    }

    switch (fieldData.source?.type) {
      case "user": {
        const clearedFromPool = fromPoolField ? { [fromPoolField]: null } : {};

        if (isBulkRelationshipField(field)) {
          if (Array.isArray(fieldData.value) && !fieldData.value.length) {
            return input;
          }
          return { ...input, [field.name]: userValueInput({ field, value: fieldData.value }) };
        }

        if (isRelationshipField(field)) {
          const value = isEmptyRelationshipValue(fieldData.value) ? null : fieldData.value;
          return {
            ...input,
            [field.name]: userValueInput({ field, value }),
            ...clearedFromPool,
          };
        }

        return {
          ...input,
          [field.name]: {
            ...attributeInput(fieldData.value),
            ...detachFromPool,
          },
          ...clearedFromPool,
        };
      }
      case "profile":
      case "schema": {
        return { ...input, [field.name]: { is_default: true, ...detachFromPool } };
      }
      default:
        return input;
    }
  }, {});
}

interface MutationFieldsParams {
  schema: ModelSchema;
  defaultValues: Record<string, FormFieldValue>;
}

/** The fields of a form that builds its own values from the schema, one for each value. */
export function mutationFields({ schema, defaultValues }: MutationFieldsParams) {
  return Object.entries(defaultValues).map(([name, defaultValue]): MutationField => {
    const relationship = schema.relationships?.find((field) => field.name === name);
    if (relationship) {
      return { name, type: "relationship", relationship, defaultValue };
    }

    const attribute = schema.attributes?.find((field) => field.name === name);
    return { name, type: attribute?.kind ?? "Text", defaultValue };
  });
}

interface PoolInputParams {
  field: MutationField;
  fieldData: RelationshipValueFromPool;
}

function poolInput({ field, fieldData }: PoolInputParams): MutationInput {
  if (!isPoolAllocation(fieldData.value)) {
    return { [field.name]: fieldData.value };
  }

  const fromPoolField = field.pool?.fromPoolRelationshipName;
  if (fromPoolField) {
    // `<rel>_from_resource_pool` is typed as a plain RelatedNodeInput: sending `prefixlen` or
    // `address_type` there is rejected by GraphQL, so the overrides ride on the payload below.
    return { [fromPoolField]: { id: fieldData.value.from_pool.id } };
  }

  if (fieldData.source.kind === NUMBER_POOL_KIND) {
    return { [field.name]: buildNumberPoolMutationValue(fieldData.value.from_pool) };
  }

  return {
    [field.name]: {
      from_pool: buildFromPoolPayload(fieldData.value.from_pool, fieldData.source.kind),
    },
  };
}

interface UserValueInputParams {
  field: MutationField;
  value: FormFieldValue["value"];
}

function userValueInput({ field, value }: UserValueInputParams) {
  if (isRelationshipField(field) || isBulkRelationshipField(field)) {
    return relationshipInput(value as NodeCore | Array<NodeCore> | null);
  }
  return attributeInput(value);
}

function relationshipInput(value: NodeCore | Array<NodeCore> | null) {
  if (value === null) {
    return null;
  }
  if (Array.isArray(value)) {
    return value.map(({ id }) => ({ id }));
  }
  return { id: value.id };
}

function attributeInput(value: FormFieldValue["value"]) {
  return { value: value === "" ? null : value };
}

interface IsSamePoolAllocationParams {
  field: MutationField;
  fieldData: FormFieldValue;
  defaultValue: FormFieldValue;
}

// Reselecting the pool that already allocated the value changes nothing, unless it asks for another number or kind.
function isSamePoolAllocation({ field, fieldData, defaultValue }: IsSamePoolAllocationParams) {
  if (
    fieldData.source?.type !== "pool" ||
    defaultValue.source?.type !== "pool" ||
    defaultValue.source.id !== fieldData.source.id
  ) {
    return false;
  }

  if (fieldData.source.kind === NUMBER_POOL_KIND && !field.pool?.fromPoolRelationshipName) {
    return stagedNumber(fieldData.value) === stagedNumber(defaultValue.value);
  }

  // Allocation is idempotent on the reservation identifier, but none is sent for the kind, so a
  // different allocated kind is a real request and must not be dropped.
  const requestedKind = isPoolAllocation(fieldData.value)
    ? fieldData.value.from_pool.allocatedKind
    : undefined;
  return !requestedKind || requestedKind === getAllocatedKind(defaultValue.value);
}

function stagedNumber(value: FormFieldValue["value"]): number | null {
  if (!isPoolAllocation(value)) return null;
  return "number" in value.from_pool ? (value.from_pool.number ?? null) : null;
}

function isPoolAllocation(
  value: FormFieldValue["value"]
): value is { from_pool: { id: string; number?: number | null; allocatedKind?: string } } {
  return value !== null && typeof value === "object" && "from_pool" in value;
}

function isRelationshipField(field: MutationField) {
  return field.type === "relationship";
}

function isBulkRelationshipField(field: MutationField) {
  return field.type === "relationship-add" || field.type === "relationship-remove";
}

function isEmptyRelationshipValue(value: FormFieldValue["value"]) {
  return value === null || (Array.isArray(value) && !value.length);
}
