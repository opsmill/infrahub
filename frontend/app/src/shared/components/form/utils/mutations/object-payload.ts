import * as R from "remeda";

import type { MetadataNodeInput } from "@/shared/api/graphql/generated/types";
import {
  getRelationshipManyPayload,
  getRelationshipOnePayload,
} from "@/shared/api/graphql/relationship-payload";
import type {
  DynamicFieldProps,
  FormFieldPool,
  FormFieldValue,
  FormMetadataValue,
  FormOwnersValue,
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
import type { MetadataNodes } from "@/entities/nodes/object/domain/model/node-metadata";
import { NUMBER_POOL_KIND } from "@/entities/resource-manager/domain/model/pool";
import type {
  AttributeSchema,
  ModelSchema,
  RelationshipSchema,
} from "@/entities/schema/domain/model/schema";

interface PayloadFieldBase {
  name: string;
  defaultValue?: FormFieldValue | null;
  pool?: FormFieldPool;
}

interface AttributePayloadField extends PayloadFieldBase {
  type: Exclude<DynamicFieldProps["type"], RelationshipFieldType> | AttributeSchema["kind"];
}

interface RelationshipPayloadField extends PayloadFieldBase {
  type: RelationshipFieldType;
  relationship: RelationshipSchema;
}

export type PayloadField = AttributePayloadField | RelationshipPayloadField;

type ObjectPayload = Record<string, unknown>;

const OBJECT_TEMPLATE_RELATIONSHIP = "object_template";

interface GetCreateObjectPayloadParams {
  fields: Array<PayloadField>;
  formData: Record<string, FormFieldValue>;
  objectTemplateId?: string;
}

export function getCreateObjectPayload({
  fields,
  formData,
  objectTemplateId,
}: GetCreateObjectPayloadParams): ObjectPayload {
  const initialPayload = objectTemplateId
    ? { [OBJECT_TEMPLATE_RELATIONSHIP]: getRelationshipOnePayload({ id: objectTemplateId }) }
    : {};

  return fields.reduce<ObjectPayload>((payload, field) => {
    const fieldData = formData[field.name];

    if (!fieldData || isFormFieldValueFromTemplate(fieldData)) {
      return payload;
    }

    if (isFormFieldValueFromPool(fieldData)) {
      if (fieldData.source.fromTemplate) {
        return payload;
      }
      return { ...payload, ...getPoolPayload({ field, fieldData }) };
    }

    if (fieldData.source?.type !== "user") {
      return payload;
    }

    // A relationship left out of a create gets the peers of the template or profile that filled it.
    if (
      isRelationshipField(field) &&
      isEmptyRelationshipValue(fieldData.value) &&
      isEmptyRelationshipValue(field.defaultValue?.value ?? null)
    ) {
      return payload;
    }

    if (isRelationshipField(field)) {
      return {
        ...payload,
        [field.name]: getRelationshipPayload({ field, value: fieldData.value as Peers }),
      };
    }

    return { ...payload, [field.name]: getAttributePayload(fieldData.value) };
  }, initialPayload);
}

// A pool creates its node from this data without reading relationship objects, so each relationship gives its peers alone.
export function getPoolAllocationPayload(params: GetCreateObjectPayloadParams): ObjectPayload {
  const cardinalityByRelationship = new Map<string, RelationshipSchema["cardinality"]>([
    [OBJECT_TEMPLATE_RELATIONSHIP, "one"],
  ]);
  for (const field of params.fields) {
    if (isRelationshipField(field)) {
      cardinalityByRelationship.set(field.name, field.relationship.cardinality);
    }
    if (field.pool?.fromPoolRelationshipName) {
      cardinalityByRelationship.set(field.pool.fromPoolRelationshipName, "one");
    }
  }

  return R.mapValues(getCreateObjectPayload(params), (value, name) => {
    const cardinality = cardinalityByRelationship.get(name);
    if (!cardinality) {
      return value;
    }
    const { peer, peers } = value as { peer?: unknown; peers?: unknown };
    return cardinality === "many" ? peers : peer;
  });
}

interface GetUpdateObjectPayloadParams {
  fields: Array<PayloadField>;
  formData: Record<string, FormFieldValue>;
}

export function getUpdateObjectPayload({
  fields,
  formData,
}: GetUpdateObjectPayloadParams): ObjectPayload {
  return fields.reduce<ObjectPayload>((payload, field) => {
    const fieldData = formData[field.name];
    if (!fieldData) return payload;

    const valuePayload = getUpdatedValuePayload({ field, fieldData });
    const metadataPayload = getUpdatedMetadataPayload({
      metadata: fieldData.metadata,
      defaultMetadata: field.defaultValue?.metadata,
    });
    if (R.isEmpty(metadataPayload)) return { ...payload, ...valuePayload };

    const fieldPayload = valuePayload[field.name];
    return {
      ...payload,
      ...valuePayload,
      [field.name]: { ...(R.isPlainObject(fieldPayload) && fieldPayload), ...metadataPayload },
    };
  }, {});
}

interface GetUpdatedValuePayloadParams {
  field: PayloadField;
  fieldData: FormFieldValue;
}

function getUpdatedValuePayload({ field, fieldData }: GetUpdatedValuePayloadParams): ObjectPayload {
  const defaultValue = field.defaultValue;

  if (defaultValue && R.isDeepEqual(withoutMetadata(fieldData), withoutMetadata(defaultValue))) {
    return {};
  }

  if (defaultValue && isSamePoolAllocation({ field, fieldData, defaultValue })) {
    return {};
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
        ? getRelationshipOnePayload(null)
        : { value: null };
      return {
        [field.name]: clearedField,
        [fromPoolField]: getRelationshipOnePayload({ id: fieldData.value.from_pool.id }),
      };
    }
    return getPoolPayload({ field, fieldData });
  }

  switch (fieldData.source?.type) {
    case "user": {
      const clearedFromPool = fromPoolField
        ? { [fromPoolField]: getRelationshipOnePayload(null) }
        : {};

      if (isBulkRelationshipField(field)) {
        if (Array.isArray(fieldData.value) && !fieldData.value.length) {
          return {};
        }
        return { [field.name]: getBulkRelationshipPayload(fieldData.value as Peers) };
      }

      if (isRelationshipField(field)) {
        return {
          [field.name]: getRelationshipPayload({ field, value: fieldData.value as Peers }),
          ...clearedFromPool,
        };
      }

      return {
        [field.name]: {
          ...getAttributePayload(fieldData.value),
          ...detachFromPool,
        },
        ...clearedFromPool,
      };
    }
    case "profile":
    case "schema": {
      return { [field.name]: { is_default: true, ...detachFromPool } };
    }
    default:
      return {};
  }
}

interface GetUpdatedMetadataPayloadParams {
  metadata?: FormMetadataValue;
  defaultMetadata?: FormMetadataValue;
}

function getUpdatedMetadataPayload({
  metadata,
  defaultMetadata,
}: GetUpdatedMetadataPayloadParams): ObjectPayload {
  if (!metadata) return {};

  const owners = getOwnersPayload(metadata.owners);
  const sources = getMetadataNodesPayload(metadata.sources);
  const ownersChanged =
    !defaultMetadata || !R.isDeepEqual(getOwnersPayload(defaultMetadata.owners), owners);
  const sourcesChanged =
    !defaultMetadata || !R.isDeepEqual(getMetadataNodesPayload(defaultMetadata.sources), sources);

  return {
    ...(ownersChanged && { owners }),
    ...(sourcesChanged && { sources }),
  };
}

function getOwnersPayload(owners: FormOwnersValue): Array<MetadataNodeInput> | null {
  switch (owners.status) {
    case "not-set":
      return null;
    case "no-owner":
      return [];
    case "has-owners":
      return getMetadataNodesPayload(owners.owners);
  }
}

// Deleted nodes are sent back too, so a save does not drop them unless the user removed them.
function getMetadataNodesPayload({ nodes, deletedIds }: MetadataNodes): Array<MetadataNodeInput> {
  return [...nodes.map(({ id }) => id), ...deletedIds].map((id) => ({ id }));
}

function withoutMetadata(fieldValue: FormFieldValue) {
  return R.omit(fieldValue, ["metadata"]);
}

interface GetFieldsFromSchemaParams {
  schema: ModelSchema;
  defaultValues: Record<string, FormFieldValue>;
}

/** The fields of a form that builds its own values from the schema, one for each value. */
export function getFieldsFromSchema({ schema, defaultValues }: GetFieldsFromSchemaParams) {
  return Object.entries(defaultValues).map(([name, defaultValue]): PayloadField => {
    const relationship = schema.relationships?.find((field) => field.name === name);
    if (relationship) {
      return { name, type: "relationship", relationship, defaultValue };
    }

    const attribute = schema.attributes?.find((field) => field.name === name);
    return { name, type: attribute?.kind ?? "Text", defaultValue };
  });
}

interface GetPoolPayloadParams {
  field: PayloadField;
  fieldData: RelationshipValueFromPool;
}

function getPoolPayload({ field, fieldData }: GetPoolPayloadParams): ObjectPayload {
  if (!("from_pool" in fieldData.value)) {
    return { [field.name]: getRelationshipOnePayload({ id: fieldData.value.id }) };
  }

  const fromPoolField = field.pool?.fromPoolRelationshipName;
  if (fromPoolField) {
    // `<rel>_from_resource_pool` peers with the pool itself, so the allocation overrides have no place on it.
    return { [fromPoolField]: getRelationshipOnePayload({ id: fieldData.value.from_pool.id }) };
  }

  if (fieldData.source.kind === NUMBER_POOL_KIND) {
    return { [field.name]: buildNumberPoolMutationValue(fieldData.value.from_pool) };
  }

  const fromPool = buildFromPoolPayload(fieldData.value.from_pool, fieldData.source.kind);
  if (isRelationshipField(field)) {
    return { [field.name]: getRelationshipOnePayload({ from_pool: fromPool }) };
  }
  return { [field.name]: { from_pool: fromPool } };
}

type Peers = NodeCore | Array<NodeCore> | null;

interface GetRelationshipPayloadParams {
  field: RelationshipPayloadField;
  value: Peers;
}

function getRelationshipPayload({ field, value }: GetRelationshipPayloadParams) {
  if (field.relationship.cardinality === "many") {
    return getRelationshipManyPayload(Array.isArray(value) ? value.map(({ id }) => ({ id })) : []);
  }
  return getRelationshipOnePayload(value && !Array.isArray(value) ? { id: value.id } : null);
}

// The bulk fields go to RelationshipAdd and RelationshipRemove, which take the peers alone; null removes every peer.
function getBulkRelationshipPayload(value: Peers) {
  return Array.isArray(value) ? value.map(({ id }) => ({ id })) : null;
}

function getAttributePayload(value: FormFieldValue["value"]) {
  return { value: value === "" ? null : value };
}

interface IsSamePoolAllocationParams {
  field: PayloadField;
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

function isRelationshipField(field: PayloadField): field is RelationshipPayloadField {
  return field.type === "relationship";
}

function isBulkRelationshipField(field: PayloadField) {
  return field.type === "relationship-add" || field.type === "relationship-remove";
}

function isEmptyRelationshipValue(value: FormFieldValue["value"]) {
  return value === null || (Array.isArray(value) && !value.length);
}
