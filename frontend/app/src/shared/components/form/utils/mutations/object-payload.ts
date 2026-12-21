import * as R from "remeda";

import type { MetadataNodeInput } from "@/shared/api/graphql/generated/types";
import {
  getRelationshipManyPayload,
  getRelationshipOnePayload,
} from "@/shared/api/graphql/relationship-payload";
import {
  OBJECT_METADATA_FIELD,
  RELATIONSHIP_BULK_ADD_PREFIX,
  RELATIONSHIP_BULK_REMOVE_PREFIX,
} from "@/shared/components/form/constants";
import type {
  FormBulkMetadata,
  FormBulkMetadataValue,
  FormFieldValue,
  FormMetadataChange,
  FormMetadataValue,
  FormOwnersValue,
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
import {
  getAllocatedKind,
  getPoolNumber,
  isPoolAllocation,
} from "@/shared/components/form/utils/pool-value";

import type { NodeCore } from "@/entities/nodes/object/domain/model/node";
import type { MetadataNodes } from "@/entities/nodes/object/domain/model/node-metadata";
import { getTemplatePoolRelationshipName } from "@/entities/nodes/object/domain/rules/get-template-pool-relationship-name";
import { NUMBER_POOL_KIND } from "@/entities/resource-manager/domain/model/pool";
import { ATTRIBUTE_KIND } from "@/entities/schema/domain/model/attribute-kind";
import type { ModelSchema, RelationshipSchema } from "@/entities/schema/domain/model/schema";

type FormValues = Record<string, FormFieldValue>;

interface BulkRelationshipField {
  relationshipName: string;
  action: "add" | "remove";
}

interface PayloadField {
  name: string;
  initialValue?: FormFieldValue;
  relationship?: RelationshipSchema;
  bulkRelationship: BulkRelationshipField | null;
  isNumberAttribute: boolean;
  fromPoolRelationshipName?: string;
}

interface RelationshipPayloadField extends PayloadField {
  relationship: RelationshipSchema;
}

type ObjectPayload = Record<string, unknown>;

interface MetadataPayload {
  owners?: Array<MetadataNodeInput> | null;
  sources?: Array<MetadataNodeInput>;
}

interface FieldPayload {
  fieldName: string;
  valuePayload: ObjectPayload;
  ownMetadataPayload: MetadataPayload;
  targetMetadataPayload: MetadataPayload;
}

const OBJECT_TEMPLATE_RELATIONSHIP = "object_template";

interface ObjectPayloadParams {
  objectSchema: ModelSchema;
  initialValues: Readonly<Partial<FormValues>> | undefined;
  submittedValues: FormValues;
}

interface GetCreateObjectPayloadParams extends ObjectPayloadParams {
  objectTemplateId?: string;
  objectMetadata?: FormMetadataChange;
  targetMetadata?: FormMetadataChange;
}

export function getCreateObjectPayload({
  objectSchema,
  initialValues,
  submittedValues,
  objectTemplateId,
  objectMetadata,
  targetMetadata,
}: GetCreateObjectPayloadParams): ObjectPayload {
  const fieldPayloads = Object.entries(submittedValues).flatMap(([name, fieldData]) => {
    const field = getPayloadField({ objectSchema, initialValues, name });
    if (!field || !fieldData) return [];

    return [
      {
        fieldName: field.name,
        valuePayload: getCreatedValuePayload({ field, fieldData }),
        ownMetadataPayload: getCreatedMetadataPayload(fieldData.metadata?.own),
        targetMetadataPayload: getCreatedMetadataPayload(fieldData.metadata?.target),
      },
    ];
  });

  return {
    ...(objectTemplateId && {
      [OBJECT_TEMPLATE_RELATIONSHIP]: getRelationshipOnePayload({ id: objectTemplateId }),
    }),
    ...composeObjectPayload({
      objectMetadataPayload: getCreatedMetadataPayload(objectMetadata?.submitted),
      targetMetadataPayload: targetMetadata && getCreatedMetadataPayload(targetMetadata.submitted),
      fieldPayloads,
    }),
  };
}

interface ComposeObjectPayloadParams {
  objectMetadataPayload: MetadataPayload;
  targetMetadataPayload: MetadataPayload | undefined;
  fieldPayloads: Array<FieldPayload>;
}

function composeObjectPayload({
  objectMetadataPayload,
  targetMetadataPayload,
  fieldPayloads,
}: ComposeObjectPayloadParams): ObjectPayload {
  return mergePayloads([
    nodeMetadataPayload({
      ...objectMetadataPayload,
      ...(targetMetadataPayload && targetPayload(targetMetadataPayload)),
      ...targetFieldsPayload(fieldPayloads),
    }),
    ...fieldPayloads.map(withOwnMetadataPayload),
  ]);
}

function mergePayloads(payloads: Array<ObjectPayload>): ObjectPayload {
  return payloads.reduce<ObjectPayload>(
    (merged, payload) => ({
      ...merged,
      ...R.mapValues(payload, (input, name) => {
        const mergedInput = merged[name];
        if (R.isPlainObject(mergedInput) && R.isPlainObject(input)) {
          return { ...mergedInput, ...input };
        }
        return input;
      }),
    }),
    {}
  );
}

function targetPayload({ owners, sources }: MetadataPayload): ObjectPayload {
  return {
    ...(owners !== undefined && { target_owners: owners }),
    ...(sources !== undefined && { target_sources: sources }),
  };
}

function targetFieldsPayload(fieldPayloads: Array<FieldPayload>): ObjectPayload {
  const fieldOwners = fieldPayloads.flatMap(({ fieldName, targetMetadataPayload: { owners } }) =>
    owners === undefined ? [] : [{ field: fieldName, owners }]
  );
  const fieldSources = fieldPayloads.flatMap(({ fieldName, targetMetadataPayload: { sources } }) =>
    sources === undefined ? [] : [{ field: fieldName, sources }]
  );

  return {
    ...(fieldOwners.length > 0 && { target_field_owners: fieldOwners }),
    ...(fieldSources.length > 0 && { target_field_sources: fieldSources }),
  };
}

interface GetCreatedValuePayloadParams {
  field: PayloadField;
  fieldData: FormFieldValue;
}

function getCreatedValuePayload({ field, fieldData }: GetCreatedValuePayloadParams): ObjectPayload {
  if (isFormFieldValueFromTemplate(fieldData)) return {};

  if (isFormFieldValueFromPool(fieldData)) {
    if (fieldData.source.fromTemplate) return {};
    return getPoolPayload({ field, fieldData });
  }

  if (fieldData.source?.type !== "user") return {};

  if (leavesPeersToTemplateOrProfile({ field, fieldData })) return {};

  if (isRelationshipField(field)) {
    return { [field.name]: getRelationshipPayload({ field, value: fieldData.value as Peers }) };
  }

  return { [field.name]: getAttributePayload(fieldData.value) };
}

interface LeavesPeersToTemplateOrProfileParams {
  field: PayloadField;
  fieldData: FormFieldValue;
}

function leavesPeersToTemplateOrProfile({
  field,
  fieldData,
}: LeavesPeersToTemplateOrProfileParams) {
  return (
    isRelationshipField(field) &&
    isEmptyRelationshipValue(fieldData.value) &&
    isEmptyRelationshipValue(field.initialValue?.value ?? null)
  );
}

function getCreatedMetadataPayload(metadata: FormMetadataValue | undefined): MetadataPayload {
  if (!metadata) return {};

  const hasSources = metadata.sources.nodes.length + metadata.sources.deletedIds.length > 0;
  return {
    ...(metadata.owners.status !== "not-set" && { owners: getOwnersPayload(metadata.owners) }),
    ...(hasSources && { sources: getMetadataNodesPayload(metadata.sources) }),
  };
}

function nodeMetadataPayload(metadataPayload: MetadataPayload | ObjectPayload): ObjectPayload {
  if (R.isEmpty(metadataPayload)) return {};
  return { [OBJECT_METADATA_FIELD]: metadataPayload };
}

function withOwnMetadataPayload({
  fieldName,
  valuePayload,
  ownMetadataPayload,
}: FieldPayload): ObjectPayload {
  if (R.isEmpty(ownMetadataPayload)) return valuePayload;

  const fieldPayload = valuePayload[fieldName];
  return {
    ...valuePayload,
    [fieldName]: { ...(R.isPlainObject(fieldPayload) && fieldPayload), ...ownMetadataPayload },
  };
}

// A pool creates its node from this data without reading relationship objects, so each relationship gives its peers alone.
export function getPoolAllocationPayload(
  params: Omit<GetCreateObjectPayloadParams, "objectMetadata" | "targetMetadata">
): ObjectPayload {
  const cardinalityByRelationship = new Map<string, RelationshipSchema["cardinality"]>([
    [OBJECT_TEMPLATE_RELATIONSHIP, "one"],
    ...(params.objectSchema.relationships ?? []).map(
      ({ name, cardinality }) => [name, cardinality] as const
    ),
  ]);

  // The pool request saves no owners or sources, so it is sent the values alone.
  const submittedValues = R.mapValues(params.submittedValues, (fieldData) =>
    fieldData ? withoutMetadata(fieldData) : fieldData
  );

  return R.mapValues(getCreateObjectPayload({ ...params, submittedValues }), (value, name) => {
    const cardinality = cardinalityByRelationship.get(name);
    if (!cardinality) {
      return value;
    }
    const { peer, peers } = value as { peer?: unknown; peers?: unknown };
    return cardinality === "many" ? peers : peer;
  });
}

interface GetUpdateObjectPayloadParams extends ObjectPayloadParams {
  objectMetadata?: FormMetadataChange;
  targetMetadata?: FormMetadataChange;
}

export function getUpdateObjectPayload({
  objectSchema,
  initialValues,
  submittedValues,
  objectMetadata,
  targetMetadata,
}: GetUpdateObjectPayloadParams): ObjectPayload {
  const fieldPayloads = Object.entries(submittedValues).flatMap(([name, fieldData]) => {
    const field = getPayloadField({ objectSchema, initialValues, name });
    if (!field || !fieldData) return [];

    return [
      {
        fieldName: field.name,
        valuePayload: getUpdatedValuePayload({ field, fieldData }),
        ownMetadataPayload: getUpdatedMetadataPayload({
          metadata: fieldData.metadata?.own,
          defaultMetadata: field.initialValue?.metadata?.own,
        }),
        targetMetadataPayload: getUpdatedMetadataPayload({
          metadata: fieldData.metadata?.target,
          defaultMetadata: field.initialValue?.metadata?.target,
        }),
      },
    ];
  });

  return composeObjectPayload({
    objectMetadataPayload: getUpdatedMetadataPayload({
      metadata: objectMetadata?.submitted,
      defaultMetadata: objectMetadata?.initial,
    }),
    targetMetadataPayload:
      targetMetadata &&
      getUpdatedMetadataPayload({
        metadata: targetMetadata.submitted,
        defaultMetadata: targetMetadata.initial,
      }),
    fieldPayloads,
  });
}

interface GetUpdatedValuePayloadParams {
  field: PayloadField;
  fieldData: FormFieldValue;
}

function getUpdatedValuePayload({ field, fieldData }: GetUpdatedValuePayloadParams): ObjectPayload {
  const initialValue = field.initialValue;

  if (initialValue && R.isDeepEqual(withoutMetadata(fieldData), withoutMetadata(initialValue))) {
    return {};
  }

  if (initialValue && isSamePoolAllocation({ field, fieldData, initialValue })) {
    return {};
  }

  const fromPoolField = field.fromPoolRelationshipName;
  const detachFromPool =
    field.isNumberAttribute && !fromPoolField && initialValue?.source?.type === "pool"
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

      if (field.bulkRelationship) {
        return getBulkRelationshipPayload({
          name: field.name,
          bulkRelationship: field.bulkRelationship,
          value: fieldData.value as Peers,
        });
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

interface GetBulkUpdateObjectPayloadParams extends ObjectPayloadParams {
  bulkMetadata?: FormBulkMetadata;
}

export function getBulkUpdateObjectPayload({
  bulkMetadata,
  ...params
}: GetBulkUpdateObjectPayloadParams): ObjectPayload {
  const valuesPayload = getUpdateObjectPayload(params);
  if (!bulkMetadata) return valuesPayload;

  const fieldPayloads = Object.entries(bulkMetadata.fields).flatMap(([name, metadata]) => {
    const fieldName = getMetadataFieldName({ objectSchema: params.objectSchema, name });
    if (!fieldName) return [];

    return [
      {
        fieldName,
        valuePayload: {},
        ownMetadataPayload: getBulkMetadataPayload(metadata.own),
        targetMetadataPayload: getBulkMetadataPayload(metadata.target),
      },
    ];
  });

  return mergePayloads([
    valuesPayload,
    composeObjectPayload({
      objectMetadataPayload: getBulkMetadataPayload(bulkMetadata.object),
      targetMetadataPayload: bulkMetadata.target && getBulkMetadataPayload(bulkMetadata.target),
      fieldPayloads,
    }),
  ]);
}

function getBulkMetadataPayload(metadata: FormBulkMetadataValue | undefined): MetadataPayload {
  if (!metadata) return {};

  const { owners, sources } = metadata;
  return {
    ...(owners.operation === "set" && { owners: getOwnersPayload(owners.value) }),
    ...(sources.operation === "set" && { sources: getMetadataNodesPayload(sources.value) }),
  };
}

interface GetMetadataFieldNameParams {
  objectSchema: ModelSchema;
  name: string;
}

function getMetadataFieldName({ objectSchema, name }: GetMetadataFieldNameParams): string | null {
  const fieldName = getBulkRelationship(name)?.relationshipName ?? name;
  const isSchemaField = [
    ...(objectSchema.attributes ?? []),
    ...(objectSchema.relationships ?? []),
  ].some((field) => field.name === fieldName);
  return isSchemaField ? fieldName : null;
}

interface GetUpdatedMetadataPayloadParams {
  metadata?: FormMetadataValue;
  defaultMetadata?: FormMetadataValue;
}

function getUpdatedMetadataPayload({
  metadata,
  defaultMetadata,
}: GetUpdatedMetadataPayloadParams): MetadataPayload {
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

function getMetadataNodesPayload({ nodes, deletedIds }: MetadataNodes): Array<MetadataNodeInput> {
  return [...nodes.map(({ id }) => id), ...deletedIds].map((id) => ({ id }));
}

function withoutMetadata(fieldValue: FormFieldValue) {
  return R.omit(fieldValue, ["metadata"]);
}

interface GetPayloadFieldParams {
  objectSchema: ModelSchema;
  initialValues: Readonly<Partial<FormValues>> | undefined;
  name: string;
}

function getPayloadField({
  objectSchema,
  initialValues,
  name,
}: GetPayloadFieldParams): PayloadField | null {
  const attribute = objectSchema.attributes?.find((field) => field.name === name);
  const relationship = objectSchema.relationships?.find((field) => field.name === name);
  const parsedBulkRelationship = getBulkRelationship(name);
  const bulkRelationship =
    parsedBulkRelationship &&
    objectSchema.relationships?.some(
      (field) => field.name === parsedBulkRelationship.relationshipName
    )
      ? parsedBulkRelationship
      : null;

  if (!attribute && !relationship && !bulkRelationship) return null;

  const isNumberAttribute =
    attribute?.kind === ATTRIBUTE_KIND.NUMBER && !Array.isArray(attribute.enum);
  const canUseFromPoolRelationship = relationship !== undefined || isNumberAttribute;

  return {
    name,
    initialValue: initialValues?.[name],
    relationship,
    bulkRelationship,
    isNumberAttribute,
    fromPoolRelationshipName: canUseFromPoolRelationship
      ? getTemplatePoolRelationshipName({ schema: objectSchema, fieldName: name })
      : undefined,
  };
}

function getBulkRelationship(name: string): BulkRelationshipField | null {
  if (name.startsWith(RELATIONSHIP_BULK_ADD_PREFIX)) {
    return { relationshipName: name.slice(RELATIONSHIP_BULK_ADD_PREFIX.length), action: "add" };
  }
  if (name.startsWith(RELATIONSHIP_BULK_REMOVE_PREFIX)) {
    return {
      relationshipName: name.slice(RELATIONSHIP_BULK_REMOVE_PREFIX.length),
      action: "remove",
    };
  }
  return null;
}

interface GetPoolPayloadParams {
  field: PayloadField;
  fieldData: RelationshipValueFromPool;
}

function getPoolPayload({ field, fieldData }: GetPoolPayloadParams): ObjectPayload {
  if (!("from_pool" in fieldData.value)) {
    return { [field.name]: getRelationshipOnePayload({ id: fieldData.value.id }) };
  }

  const fromPoolField = field.fromPoolRelationshipName;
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

interface GetBulkRelationshipPayloadParams {
  name: string;
  bulkRelationship: BulkRelationshipField;
  value: Peers;
}

function getBulkRelationshipPayload({
  name,
  bulkRelationship,
  value,
}: GetBulkRelationshipPayloadParams): ObjectPayload {
  if (Array.isArray(value)) {
    return value.length > 0 ? { [name]: value.map(({ id }) => ({ id })) } : {};
  }

  if (bulkRelationship.action === "remove") {
    return { [bulkRelationship.relationshipName]: getRelationshipManyPayload([]) };
  }

  return { [name]: null };
}

function getAttributePayload(value: FormFieldValue["value"]) {
  return { value: value === "" ? null : value };
}

interface IsSamePoolAllocationParams {
  field: PayloadField;
  fieldData: FormFieldValue;
  initialValue: FormFieldValue;
}

// Reselecting the pool that already allocated the value changes nothing, unless it asks for another number or kind.
function isSamePoolAllocation({ field, fieldData, initialValue }: IsSamePoolAllocationParams) {
  if (
    fieldData.source?.type !== "pool" ||
    initialValue.source?.type !== "pool" ||
    initialValue.source.id !== fieldData.source.id
  ) {
    return false;
  }

  if (fieldData.source.kind === NUMBER_POOL_KIND && !field.fromPoolRelationshipName) {
    return getPoolNumber(fieldData) === getPoolNumber(initialValue);
  }

  // Allocation is idempotent on the reservation identifier, but none is sent for the kind, so a
  // different allocated kind is a real request and must not be dropped.
  const requestedKind = isPoolAllocation(fieldData.value)
    ? fieldData.value.from_pool.allocatedKind
    : undefined;
  return !requestedKind || requestedKind === getAllocatedKind(initialValue.value);
}

function isRelationshipField(field: PayloadField): field is RelationshipPayloadField {
  return field.relationship !== undefined;
}

function isEmptyRelationshipValue(value: FormFieldValue["value"]) {
  return value === null || (Array.isArray(value) && !value.length);
}
