import * as R from "remeda";

import type { MetadataNodeInput } from "@/shared/api/graphql/generated/types";
import { OBJECT_LINEAGE_METADATA_FIELD } from "@/shared/components/form/constants";
import type {
  FormBulkLineageMetadataValue,
  FormFieldValue,
  FormLineageMetadataValue,
  FormOwnersValue,
} from "@/shared/components/form/type";
import type { ObjectPayload } from "@/shared/components/form/utils/mutations/payload-field";

import type { LineageMetadataNodes } from "@/entities/nodes/object/domain/model/node-metadata";
import { getLineageMetadataChanges } from "@/entities/nodes/object/domain/rules/get-lineage-metadata-changes";
import type { ObjectMetadataPermissions } from "@/entities/permission/domain/model/permission";

interface LineageMetadataPayload {
  owners?: Array<MetadataNodeInput> | null;
  sources?: Array<MetadataNodeInput>;
}

interface FieldPayload {
  fieldName: string;
  valuePayload: ObjectPayload;
  ownLineageMetadataPayload: LineageMetadataPayload;
  targetLineageMetadataPayload: LineageMetadataPayload;
}

interface ComposeObjectPayloadParams {
  objectLineageMetadataPayload: LineageMetadataPayload;
  targetLineageMetadataPayload: LineageMetadataPayload | undefined;
  fieldPayloads: Array<FieldPayload>;
}

export function composeObjectPayload({
  objectLineageMetadataPayload,
  targetLineageMetadataPayload,
  fieldPayloads,
}: ComposeObjectPayloadParams): ObjectPayload {
  return mergePayloads([
    nodeMetadataPayload({
      ...objectLineageMetadataPayload,
      ...(targetLineageMetadataPayload && targetPayload(targetLineageMetadataPayload)),
      ...targetFieldsPayload(fieldPayloads),
    }),
    ...fieldPayloads.map(withOwnLineageMetadataPayload),
  ]);
}

export function mergePayloads(payloads: Array<ObjectPayload>): ObjectPayload {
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

function targetPayload({ owners, sources }: LineageMetadataPayload): ObjectPayload {
  return {
    ...(owners !== undefined && { target_owners: owners }),
    ...(sources !== undefined && { target_sources: sources }),
  };
}

function targetFieldsPayload(fieldPayloads: Array<FieldPayload>): ObjectPayload {
  const fieldOwners = fieldPayloads.flatMap(
    ({ fieldName, targetLineageMetadataPayload: { owners } }) =>
      owners === undefined ? [] : [{ field: fieldName, owners }]
  );
  const fieldSources = fieldPayloads.flatMap(
    ({ fieldName, targetLineageMetadataPayload: { sources } }) =>
      sources === undefined ? [] : [{ field: fieldName, sources }]
  );

  return {
    ...(fieldOwners.length > 0 && { target_field_owners: fieldOwners }),
    ...(fieldSources.length > 0 && { target_field_sources: fieldSources }),
  };
}

export function getCreatedLineageMetadataPayload(
  metadata: FormLineageMetadataValue | undefined
): LineageMetadataPayload {
  if (!metadata) return {};

  const hasSources = metadata.sources.nodes.length + metadata.sources.deletedIds.length > 0;
  return {
    ...(metadata.owners.status !== "not-set" && { owners: getOwnersPayload(metadata.owners) }),
    ...(hasSources && { sources: getLineageMetadataNodesPayload(metadata.sources) }),
  };
}

function nodeMetadataPayload(
  lineageMetadataPayload: LineageMetadataPayload | ObjectPayload
): ObjectPayload {
  if (R.isEmpty(lineageMetadataPayload)) return {};
  return { [OBJECT_LINEAGE_METADATA_FIELD]: lineageMetadataPayload };
}

function withOwnLineageMetadataPayload({
  fieldName,
  valuePayload,
  ownLineageMetadataPayload,
}: FieldPayload): ObjectPayload {
  if (R.isEmpty(ownLineageMetadataPayload)) return valuePayload;

  const fieldPayload = valuePayload[fieldName];
  return {
    ...valuePayload,
    [fieldName]: {
      ...(R.isPlainObject(fieldPayload) && fieldPayload),
      ...ownLineageMetadataPayload,
    },
  };
}

export function getBulkLineageMetadataPayload(
  metadata: FormBulkLineageMetadataValue | undefined
): LineageMetadataPayload {
  if (!metadata) return {};

  const { owners, sources } = metadata;
  return {
    ...(owners.operation === "set" && { owners: getOwnersPayload(owners.value) }),
    ...(sources.operation === "set" && { sources: getLineageMetadataNodesPayload(sources.value) }),
  };
}

interface GetUpdatedLineageMetadataPayloadParams {
  permissions?: ObjectMetadataPermissions;
  metadata?: FormLineageMetadataValue;
  defaultMetadata?: FormLineageMetadataValue;
}

export function getUpdatedLineageMetadataPayload({
  permissions,
  metadata,
  defaultMetadata,
}: GetUpdatedLineageMetadataPayloadParams): LineageMetadataPayload {
  if (!metadata) return {};

  const changes = getLineageMetadataChanges(defaultMetadata, metadata);
  return {
    ...(permissions?.owners.isAllowed !== false &&
      changes.owners && { owners: getOwnersPayload(metadata.owners) }),
    ...(permissions?.sources.isAllowed !== false &&
      changes.sources && { sources: getLineageMetadataNodesPayload(metadata.sources) }),
  };
}

function getOwnersPayload(owners: FormOwnersValue): Array<MetadataNodeInput> | null {
  switch (owners.status) {
    case "not-set":
      return null;
    case "no-owner":
      return [];
    case "has-owners":
      return getLineageMetadataNodesPayload(owners.owners);
  }
}

function getLineageMetadataNodesPayload({
  nodes,
  deletedIds,
}: LineageMetadataNodes): Array<MetadataNodeInput> {
  return [...nodes.map(({ id }) => id), ...deletedIds].map((id) => ({ id }));
}

export function withoutLineageMetadata(fieldValue: FormFieldValue) {
  return R.omit(fieldValue, ["metadata"]);
}
