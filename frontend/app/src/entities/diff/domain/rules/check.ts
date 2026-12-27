import type { CheckType } from "@/shared/api/graphql/generated/types";

import {
  CATEGORIES,
  CHECK_TYPES,
  type CheckFields,
  KINDS_WITH_TARGETS,
  REPOSITORY_TESTS_LABEL,
  VALIDATION_CONCLUSIONS,
  VALIDATION_STATES,
  type ValidatorFields,
  type ValidatorKind,
} from "@/entities/diff/domain/model/check";

export const hasId = <T extends { id?: string | null }>(
  node: T | null | undefined
): node is T & { id: string } => !!node?.id;

export const isArtifactValidator = <T extends { __typename: ValidatorKind }>(
  validator: T
): validator is Extract<T, { __typename: "CoreArtifactValidator" }> =>
  validator.__typename === "CoreArtifactValidator";

export const isUserValidator = <T extends { __typename: ValidatorKind }>(
  validator: T
): validator is Extract<T, { __typename: "CoreUserValidator" }> =>
  validator.__typename === "CoreUserValidator";

/**
 * The backend runs one validator of these types on its own, and retries only its failed checks or only some of
 * its checks; the other types run with every validator of their check type.
 */
export const runsOnItsOwn = <T extends { __typename: ValidatorKind }>(validator: T) =>
  isArtifactValidator(validator) || isUserValidator(validator);

/** The API can return a validator type added after this page was built, which has no check type to request. */
export const isKnownKind = (kind: string): kind is ValidatorKind =>
  Object.hasOwn(CHECK_TYPES, kind);

export const categoryOf = (kind: string) =>
  CATEGORIES.find((category) => isKnownKind(kind) && category.kinds.includes(kind)) ??
  CATEGORIES.find((category) => category.isDefault);

export const isValidatorRunning = (validator: Pick<ValidatorFields, "state">) =>
  validator.state?.value !== VALIDATION_STATES.COMPLETED;

export const hasPassed = (validator: Pick<ValidatorFields, "state" | "conclusion">) =>
  !isValidatorRunning(validator) && validator.conclusion?.value === VALIDATION_CONCLUSIONS.SUCCESS;

/**
 * A check that runs as a whole has out-of-date failures while it runs, and a check of a target that is rendering has
 * no result yet.
 */
export const failedCountOf = (validator: ValidatorFields) => {
  if (!isValidatorRunning(validator)) return validator.failed_checks.count;
  if (!KINDS_WITH_TARGETS.includes(validator.__typename)) return 0;
  return validator.failed_checks.count - validator.unknown_checks.count;
};

/** A validator that did not pass and recorded no failed check, as when its task raised an error. */
export const hasFailedToRun = (validator: ValidatorFields) =>
  !isValidatorRunning(validator) && !hasPassed(validator) && validator.failed_checks.count === 0;

export const canRetry = (validator: ValidatorFields) =>
  !isValidatorRunning(validator) && validator.failed_checks.count > 0;

/** The API order is kept within each group, so a list does not reshuffle between two polls. */
export const needsAttentionFirst = <T extends ValidatorFields>(validators: T[]) => [
  ...validators.filter((v) => !hasPassed(v)),
  ...validators.filter(hasPassed),
];

/** A check that did not finish is retried as a failed one, as the backend does. */
export const isUnresolved = (check: CheckFields) =>
  check.conclusion?.value === VALIDATION_CONCLUSIONS.FAILURE ||
  check.conclusion?.value === VALIDATION_CONCLUSIONS.UNKNOWN;

export const checkTypeOf = (
  validator: Pick<ValidatorFields, "__typename"> & { display_label?: string | null }
): CheckType =>
  validator.__typename === "CoreRepositoryValidator" &&
  validator.display_label === REPOSITORY_TESTS_LABEL
    ? "TEST"
    : CHECK_TYPES[validator.__typename];

export const checkTypesToRun = (checkTypes: CheckType[]): CheckType[] => [...new Set(checkTypes)];
