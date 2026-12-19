import { isDeepEqual } from "remeda";

import { DEFAULT_FORM_FIELD_VALUE } from "@/shared/components/form/constants";
import type {
  AttributeValueFromPool,
  FormAttributeValue,
  FormFieldValue,
  PoolValue,
  RelationshipValueFromPool,
} from "@/shared/components/form/type";
import { makePoolSource } from "@/shared/components/form/utils/make-pool-source";

import { NUMBER_POOL_KIND } from "@/entities/resource-manager/domain/model/pool";

export type UserInput = Exclude<
  FormFieldValue,
  AttributeValueFromPool | RelationshipValueFromPool
>["value"];

export interface FormFieldValueFactory {
  fromUser(input: UserInput): FormFieldValue;
  fromPool(pool: PoolValue): FormFieldValue;
  fromDefault(): FormFieldValue;
  empty(): FormFieldValue;
}

interface FormFieldValueFactoryParams {
  currentValue: FormFieldValue | undefined;
  defaultValue?: FormFieldValue;
}

export function formFieldValueFactory({
  currentValue,
  defaultValue,
}: FormFieldValueFactoryParams): FormFieldValueFactory {
  const withCurrentOwners = (nextValue: FormFieldValue): FormFieldValue =>
    currentValue?.metadata ? { ...nextValue, metadata: currentValue.metadata } : nextValue;

  return {
    fromUser: (input) => withCurrentOwners(valueFromUser({ input, defaultValue })),
    fromPool: (pool) => withCurrentOwners(valueFromPool({ pool, currentValue, defaultValue })),
    fromDefault: () => withCurrentOwners(structuredClone(defaultValue ?? DEFAULT_FORM_FIELD_VALUE)),
    empty: () => withCurrentOwners(structuredClone(DEFAULT_FORM_FIELD_VALUE)),
  };
}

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

interface ValueFromUserParams {
  input: UserInput;
  defaultValue?: FormFieldValue;
}

function valueFromUser({ input, defaultValue }: ValueFromUserParams): FormFieldValue {
  if (defaultValue && isDeepEqual(input, defaultValue.value as UserInput)) {
    return structuredClone(defaultValue);
  }

  return { source: { type: "user" }, value: input } as FormFieldValue;
}

interface ValueFromPoolParams {
  pool: PoolValue;
  currentValue?: FormFieldValue;
  defaultValue?: FormFieldValue;
}

function valueFromPool({ pool, currentValue, defaultValue }: ValueFromPoolParams): FormFieldValue {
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
