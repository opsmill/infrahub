import { isDeepEqual } from "remeda";

import type { FormAttributeValue, FormFieldValue, PoolValue } from "@/shared/components/form/type";
import { makePoolSource } from "@/shared/components/form/utils/make-pool-source";

import { NUMBER_POOL_KIND } from "@/entities/resource-manager/domain/model/pool";

export const getAllocatedKind = (value: FormFieldValue["value"]): string | undefined => {
  if (value === null || typeof value !== "object" || Array.isArray(value)) return undefined;
  return "from_pool" in value ? value.from_pool.allocatedKind : value.__typename;
};

export const getPoolNumber = (value?: FormAttributeValue): number | null => {
  if (value?.source?.type !== "pool") return null;
  const poolValue = value.value;
  if (!poolValue || typeof poolValue !== "object" || !("from_pool" in poolValue)) return null;
  return typeof poolValue.from_pool.number === "number" ? poolValue.from_pool.number : null;
};

type PickedValue = FormFieldValue["value"] | PoolValue;

interface UpdateFormFieldValueParams {
  value: PickedValue;
  currentValue: FormFieldValue | undefined;
  defaultValue?: FormFieldValue;
}

export function updateFormFieldValue({
  value,
  currentValue,
  defaultValue,
}: UpdateFormFieldValueParams): FormFieldValue {
  const nextValue = isPickedPool(value)
    ? getPoolFieldValue({ pool: value, currentValue, defaultValue })
    : getPlainFieldValue({ value, defaultValue });

  return withCurrentMetadata(nextValue, currentValue);
}

function isPickedPool(value: PickedValue): value is PoolValue {
  return (
    value !== null && typeof value === "object" && "from_pool" in value && "kind" in value.from_pool
  );
}

interface GetPlainFieldValueParams {
  value: Exclude<PickedValue, PoolValue>;
  defaultValue?: FormFieldValue;
}

function getPlainFieldValue({ value, defaultValue }: GetPlainFieldValueParams): FormFieldValue {
  if (defaultValue && isDeepEqual(value, defaultValue.value as typeof value)) {
    return structuredClone(defaultValue);
  }

  return { source: { type: "user" }, value } as FormFieldValue;
}

interface GetPoolFieldValueParams {
  pool: PoolValue;
  currentValue?: FormFieldValue;
  defaultValue?: FormFieldValue;
}

function getPoolFieldValue({
  pool,
  currentValue,
  defaultValue,
}: GetPoolFieldValueParams): FormFieldValue {
  if (defaultValue && isOriginalAllocation({ pool, defaultValue })) {
    return structuredClone(defaultValue);
  }

  const { id, kind, name, prefixLength, allocatedKind, defaultPrefixLength, defaultAllocatedKind } =
    pool.from_pool;
  const numberToReserve =
    kind === NUMBER_POOL_KIND
      ? getNumberToReserve({
          currentValue: currentValue as FormAttributeValue | undefined,
          defaultValue: defaultValue as FormAttributeValue | undefined,
        })
      : null;

  return {
    source: makePoolSource({
      id,
      kind,
      label: name,
      defaultPrefixLength: defaultPrefixLength ?? null,
      defaultAllocatedKind: defaultAllocatedKind ?? null,
    }),
    value: {
      from_pool: {
        id,
        ...(prefixLength !== undefined && { prefixLength }),
        ...(allocatedKind !== undefined && { allocatedKind }),
        ...(numberToReserve !== null && { number: numberToReserve }),
      },
    },
  };
}

interface IsOriginalAllocationParams {
  pool: PoolValue;
  defaultValue: FormFieldValue;
}

function isOriginalAllocation({ pool, defaultValue }: IsOriginalAllocationParams): boolean {
  const requestedKind = pool.from_pool.allocatedKind;
  return (
    defaultValue.source?.type === "pool" &&
    defaultValue.source.id === pool.from_pool.id &&
    (!requestedKind || requestedKind === getAllocatedKind(defaultValue.value))
  );
}

interface GetNumberToReserveParams {
  currentValue?: FormAttributeValue;
  defaultValue?: FormAttributeValue;
}

function getNumberToReserve({ currentValue, defaultValue }: GetNumberToReserveParams) {
  const stagedNumber = getPoolNumber(currentValue);
  if (stagedNumber !== null) return stagedNumber;

  if (defaultValue?.source?.type === "user" && typeof defaultValue.value === "number") {
    return defaultValue.value;
  }

  return getPoolNumber(defaultValue);
}

function withCurrentMetadata(
  nextValue: FormFieldValue,
  currentValue: FormFieldValue | undefined
): FormFieldValue {
  if (!currentValue?.metadata) return nextValue;
  return { ...nextValue, metadata: currentValue.metadata };
}
