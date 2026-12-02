import type { CheckType } from "@/shared/api/graphql/generated/types";

import { isValidatorRunning, VALIDATION_CONCLUSIONS } from "@/entities/diff/domain/model/check";
import type { GetValidatorDetailsResult } from "@/entities/diff/domain/use-cases/get-validator-details";
import type { GetValidatorsResult } from "@/entities/diff/domain/use-cases/get-validators";

export type ValidatorItem = GetValidatorsResult[number];
export type ValidatorKind = ValidatorItem["__typename"];
type CheckEdges = NonNullable<NonNullable<GetValidatorDetailsResult>["checks"]["edges"]>;
type CheckEdge = CheckEdges extends ReadonlyArray<infer Edge> ? Edge : never;
type CheckNode = NonNullable<NonNullable<CheckEdge>["node"]>;
export type CheckItem = CheckNode & { id: string };

export const isCheckItem = (node: CheckNode | null | undefined): node is CheckItem => !!node?.id;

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

export const KIND_LABELS: Record<ValidatorKind, string> = {
  CoreArtifactValidator: "Artifact",
  CoreDataValidator: "Data",
  CoreSchemaValidator: "Schema",
  CoreGeneratorValidator: "Generator",
  CoreRepositoryValidator: "Repository",
  CoreUserValidator: "User",
};

export const CHECK_TYPES: Record<ValidatorKind, CheckType> = {
  CoreArtifactValidator: "ARTIFACT",
  CoreDataValidator: "DATA",
  CoreSchemaValidator: "SCHEMA",
  CoreGeneratorValidator: "GENERATOR",
  CoreRepositoryValidator: "REPOSITORY",
  CoreUserValidator: "USER",
};

/** Only artifact checks can retry or run some of their checks; the other types run as a whole. */
export const RUN_KIND_DESCRIPTIONS: Record<ValidatorKind, string> = {
  CoreArtifactValidator: "Renders the artifacts that this branch changes, as the pipeline does",
  CoreGeneratorValidator: "Runs all generator checks again",
  CoreUserValidator: "Runs all user-defined checks and repository checks again",
  CoreRepositoryValidator: "Runs all repository checks and user-defined checks again",
  CoreDataValidator: "Runs the data integrity check again",
  CoreSchemaValidator: "Runs the schema integrity check again",
};

/** Check types that hold one check per target, so their failures stay valid while one target runs again. */
const KINDS_WITH_TARGETS: ValidatorKind[] = [
  "CoreArtifactValidator",
  "CoreGeneratorValidator",
  "CoreUserValidator",
];

const TYPE_PREFIX =
  /^(Artifact Validator|Generator Validator|Repository Validator|Generator|Repository|Check): /;

export const isArtifactValidator = (validator: ValidatorItem) =>
  validator.__typename === "CoreArtifactValidator";

export const nameOf = (validator: ValidatorItem) => {
  const definitionName =
    validator.__typename === "CoreArtifactValidator"
      ? validator.definition?.node?.display_label
      : undefined;
  return definitionName || (validator.display_label ?? validator.id).replace(TYPE_PREFIX, "");
};

export const checkCountOf = (validator: ValidatorItem) => validator.checks.count;

/** A check that runs as a whole has out-of-date failures while it runs. */
export const failedCountOf = (validator: ValidatorItem) =>
  isValidatorRunning(validator) && !KINDS_WITH_TARGETS.includes(validator.__typename)
    ? 0
    : validator.failed_checks.count;

export const canRetry = (validator: ValidatorItem) =>
  !isValidatorRunning(validator) && validator.failed_checks.count > 0;

/** Rows that failed or still run, then the rows that passed, each group in the order the API returns them. */
export const needsAttentionFirst = (validators: ValidatorItem[]) => [
  ...validators.filter(
    (v) => isValidatorRunning(v) || v.conclusion?.value !== VALIDATION_CONCLUSIONS.SUCCESS
  ),
  ...validators.filter(
    (v) => !isValidatorRunning(v) && v.conclusion?.value === VALIDATION_CONCLUSIONS.SUCCESS
  ),
];

/** A check whose latest result failed, or did not finish. */
export const isUnresolved = (check: CheckItem) =>
  check.conclusion?.value === VALIDATION_CONCLUSIONS.FAILURE ||
  check.conclusion?.value === VALIDATION_CONCLUSIONS.UNKNOWN;

export const sumOf = <T>(items: T[], fn: (item: T) => number) =>
  items.reduce((total, item) => total + fn(item), 0);

const NUMBER_FORMAT = new Intl.NumberFormat("en-US");

export const formatCount = (n: number) => NUMBER_FORMAT.format(n);

export const plural = (n: number, one: string, many: string) =>
  `${formatCount(n)} ${n === 1 ? one : many}`;

export const firstLine = (text: string) => text.split("\n")[0] ?? "";
