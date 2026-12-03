import type { CheckType } from "@/shared/api/graphql/generated/types";

import {
  CHECK_TYPES,
  type CheckFields,
  KINDS_WITH_TARGETS,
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

/** Validators that failed or still run, then the ones that passed, each group in the order the API returns them. */
export const needsAttentionFirst = <T extends ValidatorFields>(validators: T[]) => [
  ...validators.filter((v) => !hasPassed(v)),
  ...validators.filter(hasPassed),
];

/** A check whose latest result failed, or did not finish. */
export const isUnresolved = (check: CheckFields) =>
  check.conclusion?.value === VALIDATION_CONCLUSIONS.FAILURE ||
  check.conclusion?.value === VALIDATION_CONCLUSIONS.UNKNOWN;

/** The user-defined check type also runs the repository checks, so asking for both would run them twice. */
export const checkTypesToRun = (kinds: ValidatorKind[]): CheckType[] => {
  const unique = [...new Set(kinds)];
  return unique
    .filter((kind) => kind !== "CoreRepositoryValidator" || !unique.includes("CoreUserValidator"))
    .map((kind) => CHECK_TYPES[kind]);
};

/** The check types that a request of `checkType` runs: user-defined and repository checks run together. */
export const checkTypesRunBy = (checkType: CheckType): CheckType[] =>
  checkType === "USER" || checkType === "REPOSITORY" ? ["USER", "REPOSITORY"] : [checkType];
