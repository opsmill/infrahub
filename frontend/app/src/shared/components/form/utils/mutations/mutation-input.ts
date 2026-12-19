import * as R from "remeda";

import {
  relationshipManyInput,
  relationshipOneInput,
} from "@/shared/api/graphql/relationship-input";
import type {
  DynamicFieldProps,
  FormFieldPool,
  FormFieldValue,
  RelationshipFieldType,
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

interface MutationFieldBase {
  name: string;
  defaultValue?: FormFieldValue | null;
  pool?: FormFieldPool;
}

interface AttributeMutationField extends MutationFieldBase {
  type: Exclude<DynamicFieldProps["type"], RelationshipFieldType> | AttributeSchema["kind"];
}

interface RelationshipMutationField extends MutationFieldBase {
  type: RelationshipFieldType;
  relationship: RelationshipSchema;
}

export type MutationField = AttributeMutationField | RelationshipMutationField;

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

    if (isRelationshipField(field)) {
      return {
        ...input,
        [field.name]: relationshipInput({ field, value: fieldData.value as Peers }),
      };
    }

    return { ...input, [field.name]: attributeInput(fieldData.value) };
  }, initialInput);
}

// A pool creates its node from this data without reading relationship inputs, so each relationship gives its peers alone.
export function allocationNodeData(params: CreateMutationInputParams): MutationInput {
  const relationships = new Map(
    params.fields.filter(isRelationshipField).map((field) => [field.name, field.relationship])
  );

  return R.mapValues(createMutationInput(params), (value, name) => {
    const relationship = relationships.get(name);
    if (!relationship) {
      return value;
    }
    const { peer, peers } = value as { peer?: unknown; peers?: unknown };
    return relationship.cardinality === "many" ? peers : peer;
  });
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
        const clearedField = isRelationshipField(field)
          ? relationshipOneInput(null)
          : { value: null };
        return {
          ...input,
          [field.name]: clearedField,
          [fromPoolField]: relationshipOneInput({ id: fieldData.value.from_pool.id }),
        };
      }
      return { ...input, ...poolInput({ field, fieldData }) };
    }

    switch (fieldData.source?.type) {
      case "user": {
        const clearedFromPool = fromPoolField
          ? { [fromPoolField]: relationshipOneInput(null) }
          : {};

        if (isBulkRelationshipField(field)) {
          if (Array.isArray(fieldData.value) && !fieldData.value.length) {
            return input;
          }
          return { ...input, [field.name]: bulkRelationshipInput(fieldData.value as Peers) };
        }

        if (isRelationshipField(field)) {
          return {
            ...input,
            [field.name]: relationshipInput({ field, value: fieldData.value as Peers }),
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
  if (!("from_pool" in fieldData.value)) {
    return { [field.name]: relationshipOneInput({ id: fieldData.value.id }) };
  }

  const fromPoolField = field.pool?.fromPoolRelationshipName;
  if (fromPoolField) {
    // `<rel>_from_resource_pool` peers with the pool itself, so the allocation overrides have no place on it.
    return { [fromPoolField]: relationshipOneInput({ id: fieldData.value.from_pool.id }) };
  }

  if (fieldData.source.kind === NUMBER_POOL_KIND) {
    return { [field.name]: buildNumberPoolMutationValue(fieldData.value.from_pool) };
  }

  const fromPool = buildFromPoolPayload(fieldData.value.from_pool, fieldData.source.kind);
  if (isRelationshipField(field)) {
    return { [field.name]: relationshipOneInput({ from_pool: fromPool }) };
  }
  return { [field.name]: { from_pool: fromPool } };
}

type Peers = NodeCore | Array<NodeCore> | null;

interface RelationshipInputParams {
  field: RelationshipMutationField;
  value: Peers;
}

function relationshipInput({ field, value }: RelationshipInputParams) {
  if (field.relationship.cardinality === "many") {
    return relationshipManyInput(Array.isArray(value) ? value.map(({ id }) => ({ id })) : []);
  }
  return relationshipOneInput(value && !Array.isArray(value) ? { id: value.id } : null);
}

// The bulk fields go to RelationshipAdd and RelationshipRemove, which take the peers alone; null removes every peer.
function bulkRelationshipInput(value: Peers) {
  return Array.isArray(value) ? value.map(({ id }) => ({ id })) : null;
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

function isRelationshipField(field: MutationField): field is RelationshipMutationField {
  return field.type === "relationship";
}

function isBulkRelationshipField(field: MutationField) {
  return field.type === "relationship-add" || field.type === "relationship-remove";
}

function isEmptyRelationshipValue(value: FormFieldValue["value"]) {
  return value === null || (Array.isArray(value) && !value.length);
}
