import * as R from "remeda";

import { DEFAULT_FORM_FIELD_VALUE } from "@/shared/components/form/constants";
import type {
  AttributeValueFromPool,
  FormAttributeValue,
  FormFieldValue,
  FormRelationshipValue,
  PoolValue,
  RelationshipValueFromPool,
} from "@/shared/components/form/type";
import { makePoolSource } from "@/shared/components/form/utils/make-pool-source";
import { getAllocatedKind, getPoolNumber } from "@/shared/components/form/utils/pool-value";

import { NUMBER_POOL_KIND } from "@/entities/resource-manager/domain/model/pool";

export type UserInput<TValue extends FormFieldValue = FormFieldValue> = Exclude<
  TValue,
  AttributeValueFromPool | RelationshipValueFromPool
>["value"];

export interface FormFieldValueFactory<TValue extends FormFieldValue = FormFieldValue> {
  fromUser(input: UserInput<TValue>): FormFieldValue;
  fromPool(pool: PoolValue): FormFieldValue;
  fromDefault(): FormFieldValue;
  empty(): FormFieldValue;
}

type FieldValueTypeOf<TValue extends FormFieldValue> = [TValue] extends [FormAttributeValue]
  ? FormAttributeValue
  : [TValue] extends [FormRelationshipValue]
    ? FormRelationshipValue
    : FormFieldValue;

interface FormFieldValueFactoryParams<TValue extends FormFieldValue> {
  currentValue: NoInfer<FieldValueTypeOf<TValue>> | undefined;
  defaultValue?: TValue;
}

export function formFieldValueFactory<TValue extends FormFieldValue = FormFieldValue>({
  currentValue,
  defaultValue,
}: FormFieldValueFactoryParams<TValue>): FormFieldValueFactory<FieldValueTypeOf<TValue>> {
  const withCurrentMetadata = (nextValue: FormFieldValue): FormFieldValue =>
    currentValue?.metadata ? { ...nextValue, metadata: currentValue.metadata } : nextValue;

  return {
    fromUser: (input) => withCurrentMetadata(valueFromUser({ input, defaultValue })),
    fromPool: (pool) => withCurrentMetadata(valueFromPool({ pool, currentValue, defaultValue })),
    fromDefault: () =>
      withCurrentMetadata(structuredClone(defaultValue ?? DEFAULT_FORM_FIELD_VALUE)),
    empty: () => withCurrentMetadata(structuredClone(DEFAULT_FORM_FIELD_VALUE)),
  };
}

interface ValueFromUserParams {
  input: UserInput;
  defaultValue?: FormFieldValue;
}

function valueFromUser({ input, defaultValue }: ValueFromUserParams): FormFieldValue {
  if (defaultValue && R.isDeepEqual(input, defaultValue.value as UserInput)) {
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
          currentValue,
          defaultValue,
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
  currentValue?: FormFieldValue;
  defaultValue?: FormFieldValue;
}

function getNumberToReserve({ currentValue, defaultValue }: GetNumberToReserveParams) {
  const stagedNumber = getPoolNumber(currentValue);
  if (stagedNumber !== null) return stagedNumber;

  if (defaultValue?.source?.type === "user" && typeof defaultValue.value === "number") {
    return defaultValue.value;
  }

  return getPoolNumber(defaultValue);
}
