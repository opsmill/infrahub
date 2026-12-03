import type { CheckType } from "@/shared/api/graphql/generated/types";

import type { GetValidatorDetailsResult } from "@/entities/diff/domain/use-cases/get-validator-details";
import type { GetValidatorsResult } from "@/entities/diff/domain/use-cases/get-validators";

export const CHECK_OBJECT = "CoreCheck";

export const VALIDATION_STATES = {
  COMPLETED: "completed",
};

export const VALIDATION_CONCLUSIONS = {
  UNKNOWN: "unknown",
  FAILURE: "failure",
  SUCCESS: "success",
};

export type ValidatorItem = GetValidatorsResult[number];
export type ValidatorKind = ValidatorItem["__typename"];
type ArtifactValidatorItem = Extract<ValidatorItem, { __typename: "CoreArtifactValidator" }>;

type CheckEdges = NonNullable<NonNullable<GetValidatorDetailsResult>["checks"]["edges"]>;
type CheckEdge = CheckEdges extends ReadonlyArray<infer Edge> ? Edge : never;
type CheckNode = NonNullable<NonNullable<CheckEdge>["node"]>;
export type CheckItem = CheckNode & { id: string };

export type Category = {
  id: string;
  label: string;
  kinds: ValidatorKind[];
  alwaysShown?: boolean;
};

/** Data, schema and repository checks run for every proposed change, so only their category is always listed. */
export const CATEGORIES: Category[] = [
  { id: "artifacts", label: "Artifacts", kinds: ["CoreArtifactValidator"] },
  { id: "generators", label: "Generators", kinds: ["CoreGeneratorValidator"] },
  { id: "user", label: "User-defined checks", kinds: ["CoreUserValidator"] },
  {
    id: "system",
    label: "System checks",
    kinds: ["CoreDataValidator", "CoreSchemaValidator", "CoreRepositoryValidator"],
    alwaysShown: true,
  },
];

export const VALIDATOR_KINDS: ValidatorKind[] = [
  "CoreArtifactValidator",
  "CoreDataValidator",
  "CoreSchemaValidator",
  "CoreGeneratorValidator",
  "CoreRepositoryValidator",
  "CoreUserValidator",
];

export const CHECK_TYPES: Record<ValidatorKind, CheckType> = {
  CoreArtifactValidator: "ARTIFACT",
  CoreDataValidator: "DATA",
  CoreSchemaValidator: "SCHEMA",
  CoreGeneratorValidator: "GENERATOR",
  CoreRepositoryValidator: "REPOSITORY",
  CoreUserValidator: "USER",
};

/** Check types that hold one check per target, so their failures stay valid while one target runs again. */
const KINDS_WITH_TARGETS: ValidatorKind[] = [
  "CoreArtifactValidator",
  "CoreGeneratorValidator",
  "CoreUserValidator",
];

export const isCheckItem = (node: CheckNode | null | undefined): node is CheckItem => !!node?.id;

export const isArtifactValidator = (validator: ValidatorItem): validator is ArtifactValidatorItem =>
  validator.__typename === "CoreArtifactValidator";

export const isValidatorRunning = (validator: { state: { value?: string | null } | null }) =>
  validator.state?.value !== VALIDATION_STATES.COMPLETED;

export const hasPassed = (validator: ValidatorItem) =>
  !isValidatorRunning(validator) && validator.conclusion?.value === VALIDATION_CONCLUSIONS.SUCCESS;

/** A check that runs as a whole has out-of-date failures while it runs. */
export const failedCountOf = (validator: ValidatorItem) =>
  isValidatorRunning(validator) && !KINDS_WITH_TARGETS.includes(validator.__typename)
    ? 0
    : validator.failed_checks.count;

export const canRetry = (validator: ValidatorItem) =>
  !isValidatorRunning(validator) && validator.failed_checks.count > 0;

/** Validators that failed or still run, then the ones that passed, each group in the order the API returns them. */
export const needsAttentionFirst = (validators: ValidatorItem[]) => [
  ...validators.filter((v) => !hasPassed(v)),
  ...validators.filter(hasPassed),
];

/** A check whose latest result failed, or did not finish. */
export const isUnresolved = (check: CheckItem) =>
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
