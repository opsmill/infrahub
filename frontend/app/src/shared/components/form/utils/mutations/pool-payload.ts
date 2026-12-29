import { getRelationshipOnePayload } from "@/shared/api/graphql/relationship-payload";
import type { FormFieldValue, RelationshipValueFromPool } from "@/shared/components/form/type";
import {
  buildFromPoolPayload,
  buildNumberPoolMutationValue,
} from "@/shared/components/form/utils/mutations/buildFromPoolMutationValue";
import type {
  ObjectPayload,
  PayloadField,
} from "@/shared/components/form/utils/mutations/payload-field";
import { isRelationshipField } from "@/shared/components/form/utils/mutations/payload-field";
import {
  getAllocatedKind,
  getPoolNumber,
  isPoolAllocation,
} from "@/shared/components/form/utils/pool-value";

import { NUMBER_POOL_KIND } from "@/entities/resource-manager/domain/model/pool";

interface GetPoolPayloadParams {
  field: PayloadField;
  fieldData: RelationshipValueFromPool;
}

export function getPoolPayload({ field, fieldData }: GetPoolPayloadParams): ObjectPayload {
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

interface IsSamePoolAllocationParams {
  field: PayloadField;
  fieldData: FormFieldValue;
  initialValue: FormFieldValue;
}

// Reselecting the pool that already allocated the value changes nothing, unless it asks for another number or kind.
export function isSamePoolAllocation({
  field,
  fieldData,
  initialValue,
}: IsSamePoolAllocationParams) {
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
