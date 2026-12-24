import * as R from "remeda";

import { getRelationshipOnePayload } from "@/shared/api/graphql/relationship-payload";
import type { FormFieldValue } from "@/shared/components/form/type";
import {
  isFormFieldValueFromPool,
  isFormFieldValueFromTemplate,
} from "@/shared/components/form/type";
import { withoutLineageMetadata } from "@/shared/components/form/utils/mutations/lineage-metadata-payload";
import type {
  ObjectPayload,
  PayloadField,
} from "@/shared/components/form/utils/mutations/payload-field";
import { isRelationshipField } from "@/shared/components/form/utils/mutations/payload-field";
import {
  getPoolPayload,
  isSamePoolAllocation,
} from "@/shared/components/form/utils/mutations/pool-payload";
import type { Peers } from "@/shared/components/form/utils/mutations/relationship-payload";
import {
  getBulkRelationshipPayload,
  getRelationshipPayload,
  leavesPeersToTemplateOrProfile,
} from "@/shared/components/form/utils/mutations/relationship-payload";
import { isPoolAllocation } from "@/shared/components/form/utils/pool-value";

interface GetCreatedValuePayloadParams {
  field: PayloadField;
  fieldData: FormFieldValue;
}

export function getCreatedValuePayload({
  field,
  fieldData,
}: GetCreatedValuePayloadParams): ObjectPayload {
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

interface GetUpdatedValuePayloadParams {
  field: PayloadField;
  fieldData: FormFieldValue;
}

export function getUpdatedValuePayload({
  field,
  fieldData,
}: GetUpdatedValuePayloadParams): ObjectPayload {
  const initialValue = field.initialValue;

  if (
    initialValue &&
    R.isDeepEqual(withoutLineageMetadata(fieldData), withoutLineageMetadata(initialValue))
  ) {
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

function getAttributePayload(value: FormFieldValue["value"]) {
  return { value: value === "" ? null : value };
}
