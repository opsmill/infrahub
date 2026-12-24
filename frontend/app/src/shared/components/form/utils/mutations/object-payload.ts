import * as R from "remeda";

import { getRelationshipOnePayload } from "@/shared/api/graphql/relationship-payload";
import type {
  FormBulkLineageMetadata,
  FormLineageMetadataChange,
} from "@/shared/components/form/type";
import {
  getCreatedValuePayload,
  getUpdatedValuePayload,
} from "@/shared/components/form/utils/mutations/field-value-payload";
import {
  composeObjectPayload,
  getBulkLineageMetadataPayload,
  getCreatedLineageMetadataPayload,
  getUpdatedLineageMetadataPayload,
  mergePayloads,
  withoutLineageMetadata,
} from "@/shared/components/form/utils/mutations/lineage-metadata-payload";
import type {
  FormValues,
  ObjectPayload,
} from "@/shared/components/form/utils/mutations/payload-field";
import { getPayloadField } from "@/shared/components/form/utils/mutations/payload-field";

import type { ObjectMetadataPermissions } from "@/entities/permission/domain/model/permission";
import type { ModelSchema, RelationshipSchema } from "@/entities/schema/domain/model/schema";

const OBJECT_TEMPLATE_RELATIONSHIP = "object_template";

interface ObjectPayloadParams {
  objectSchema: ModelSchema;
  initialValues: Readonly<Partial<FormValues>> | undefined;
  submittedValues: FormValues;
}

interface GetCreateObjectPayloadParams extends ObjectPayloadParams {
  objectTemplateId?: string;
  objectLineageMetadata?: FormLineageMetadataChange;
  targetLineageMetadata?: FormLineageMetadataChange;
}

export function getCreateObjectPayload({
  objectSchema,
  initialValues,
  submittedValues,
  objectTemplateId,
  objectLineageMetadata,
  targetLineageMetadata,
}: GetCreateObjectPayloadParams): ObjectPayload {
  const fieldPayloads = Object.entries(submittedValues).flatMap(([name, fieldData]) => {
    const field = getPayloadField({ objectSchema, initialValues, name });
    if (!field || !fieldData) return [];

    return [
      {
        fieldName: field.name,
        valuePayload: getCreatedValuePayload({ field, fieldData }),
        ownLineageMetadataPayload: getCreatedLineageMetadataPayload(fieldData.metadata?.own),
        targetLineageMetadataPayload: getCreatedLineageMetadataPayload(fieldData.metadata?.target),
      },
    ];
  });

  return {
    ...(objectTemplateId && {
      [OBJECT_TEMPLATE_RELATIONSHIP]: getRelationshipOnePayload({ id: objectTemplateId }),
    }),
    ...composeObjectPayload({
      objectLineageMetadataPayload: getCreatedLineageMetadataPayload(
        objectLineageMetadata?.submitted
      ),
      targetLineageMetadataPayload:
        targetLineageMetadata && getCreatedLineageMetadataPayload(targetLineageMetadata.submitted),
      fieldPayloads,
    }),
  };
}

// A pool creates its node from this data without reading relationship objects, so each relationship gives its peers alone.
export function getPoolAllocationPayload(
  params: Omit<GetCreateObjectPayloadParams, "objectLineageMetadata" | "targetLineageMetadata">
): ObjectPayload {
  const cardinalityByRelationship = new Map<string, RelationshipSchema["cardinality"]>([
    [OBJECT_TEMPLATE_RELATIONSHIP, "one"],
    ...(params.objectSchema.relationships ?? []).map(
      ({ name, cardinality }) => [name, cardinality] as const
    ),
  ]);

  // The pool request saves no owners or sources, so it is sent the values alone.
  const submittedValues = R.mapValues(params.submittedValues, (fieldData) =>
    fieldData ? withoutLineageMetadata(fieldData) : fieldData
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
  metadataPermissions?: ObjectMetadataPermissions;
  objectLineageMetadata?: FormLineageMetadataChange;
  targetLineageMetadata?: FormLineageMetadataChange;
}

export function getUpdateObjectPayload({
  metadataPermissions,
  objectSchema,
  initialValues,
  submittedValues,
  objectLineageMetadata,
  targetLineageMetadata,
}: GetUpdateObjectPayloadParams): ObjectPayload {
  const fieldPayloads = Object.entries(submittedValues).flatMap(([name, fieldData]) => {
    const field = getPayloadField({ objectSchema, initialValues, name });
    if (!field || !fieldData) return [];

    return [
      {
        fieldName: field.name,
        valuePayload: getUpdatedValuePayload({ field, fieldData }),
        ownLineageMetadataPayload: getUpdatedLineageMetadataPayload({
          metadata: fieldData.metadata?.own,
          defaultMetadata: field.initialValue?.metadata?.own,
        }),
        targetLineageMetadataPayload: getUpdatedLineageMetadataPayload({
          permissions: metadataPermissions,
          metadata: fieldData.metadata?.target,
          defaultMetadata: field.initialValue?.metadata?.target,
        }),
      },
    ];
  });

  return composeObjectPayload({
    objectLineageMetadataPayload: getUpdatedLineageMetadataPayload({
      permissions: metadataPermissions,
      metadata: objectLineageMetadata?.submitted,
      defaultMetadata: objectLineageMetadata?.initial,
    }),
    targetLineageMetadataPayload:
      targetLineageMetadata &&
      getUpdatedLineageMetadataPayload({
        permissions: metadataPermissions,
        metadata: targetLineageMetadata.submitted,
        defaultMetadata: targetLineageMetadata.initial,
      }),
    fieldPayloads,
  });
}

interface GetBulkUpdateObjectPayloadParams extends ObjectPayloadParams {
  bulkLineageMetadata?: FormBulkLineageMetadata;
}

export function getBulkUpdateObjectPayload({
  bulkLineageMetadata,
  ...params
}: GetBulkUpdateObjectPayloadParams): ObjectPayload {
  const valuesPayload = getUpdateObjectPayload(params);
  if (!bulkLineageMetadata) return valuesPayload;

  const fieldPayloads = Object.entries(bulkLineageMetadata.fields).map(([fieldName, metadata]) => ({
    fieldName,
    valuePayload: {},
    ownLineageMetadataPayload: getBulkLineageMetadataPayload(metadata.own),
    targetLineageMetadataPayload: getBulkLineageMetadataPayload(metadata.target),
  }));

  return mergePayloads([
    valuesPayload,
    composeObjectPayload({
      objectLineageMetadataPayload: getBulkLineageMetadataPayload(bulkLineageMetadata.object),
      targetLineageMetadataPayload:
        bulkLineageMetadata.target && getBulkLineageMetadataPayload(bulkLineageMetadata.target),
      fieldPayloads,
    }),
  ]);
}
