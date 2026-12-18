import type { CheckType } from "@/shared/api/graphql/generated/types";

export const CHECK_OBJECT = "CoreCheck";

export const VALIDATION_STATES = {
  COMPLETED: "completed",
};

export const VALIDATION_CONCLUSIONS = {
  UNKNOWN: "unknown",
  FAILURE: "failure",
  SUCCESS: "success",
};

export type ValidatorKind =
  | "CoreArtifactValidator"
  | "CoreDataValidator"
  | "CoreSchemaValidator"
  | "CoreGeneratorValidator"
  | "CoreRepositoryValidator"
  | "CoreUserValidator";

type AttributeValue = { value?: string | null } | null;

export type ValidatorFields = {
  __typename: ValidatorKind;
  state: AttributeValue;
  conclusion: AttributeValue;
  failed_checks: { count: number };
  unknown_checks: { count: number };
};

export type CheckFields = { conclusion: AttributeValue };

export const KIND_LABELS: Record<ValidatorKind, string> = {
  CoreArtifactValidator: "Artifact",
  CoreDataValidator: "Data",
  CoreSchemaValidator: "Schema",
  CoreGeneratorValidator: "Generator",
  CoreRepositoryValidator: "Repository",
  CoreUserValidator: "User-defined",
};

export type CategoryId = "artifacts" | "generators" | "user" | "system";

export type Category = {
  id: CategoryId;
  label: string;
  kinds: ValidatorKind[];
  alwaysShown?: boolean;
  /** Receives the validators of a type this page does not know, such as one added after it was built. */
  isDefault?: boolean;
};

/** Data, schema and repository checks are the pipeline's own checks, so only their category is always listed. */
export const CATEGORIES: Category[] = [
  { id: "artifacts", label: "Artifacts", kinds: ["CoreArtifactValidator"] },
  { id: "generators", label: "Generators", kinds: ["CoreGeneratorValidator"] },
  { id: "user", label: "User-defined checks", kinds: ["CoreUserValidator"] },
  {
    id: "system",
    label: "System checks",
    kinds: ["CoreDataValidator", "CoreSchemaValidator", "CoreRepositoryValidator"],
    alwaysShown: true,
    isDefault: true,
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

/** The repository tests record their results in a repository validator with this label, and run with their own type. */
export const REPOSITORY_TESTS_LABEL = "Repository Tests Validator";

/**
 * Check types that record one check per target and update it when that target finishes, so their failures stay valid
 * during a run.
 */
export const KINDS_WITH_TARGETS: ValidatorKind[] = [
  "CoreArtifactValidator",
  "CoreGeneratorValidator",
  "CoreUserValidator",
];
