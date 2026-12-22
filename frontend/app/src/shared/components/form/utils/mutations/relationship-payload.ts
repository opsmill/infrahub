import {
  getRelationshipManyPayload,
  getRelationshipOnePayload,
} from "@/shared/api/graphql/relationship-payload";
import type { FormFieldValue } from "@/shared/components/form/type";
import type {
  BulkRelationshipField,
  ObjectPayload,
  PayloadField,
  RelationshipPayloadField,
} from "@/shared/components/form/utils/mutations/payload-field";
import { isRelationshipField } from "@/shared/components/form/utils/mutations/payload-field";

import type { NodeCore } from "@/entities/nodes/object/domain/model/node";

interface LeavesPeersToTemplateOrProfileParams {
  field: PayloadField;
  fieldData: FormFieldValue;
}

export function leavesPeersToTemplateOrProfile({
  field,
  fieldData,
}: LeavesPeersToTemplateOrProfileParams) {
  return (
    isRelationshipField(field) &&
    isEmptyRelationshipValue(fieldData.value) &&
    isEmptyRelationshipValue(field.initialValue?.value ?? null)
  );
}

export type Peers = NodeCore | Array<NodeCore> | null;

interface GetRelationshipPayloadParams {
  field: RelationshipPayloadField;
  value: Peers;
}

export function getRelationshipPayload({ field, value }: GetRelationshipPayloadParams) {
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

export function getBulkRelationshipPayload({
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

function isEmptyRelationshipValue(value: FormFieldValue["value"]) {
  return value === null || (Array.isArray(value) && !value.length);
}
