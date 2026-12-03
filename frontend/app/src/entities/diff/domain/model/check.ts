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
export const KINDS_WITH_TARGETS: ValidatorKind[] = [
  "CoreArtifactValidator",
  "CoreGeneratorValidator",
  "CoreUserValidator",
];
