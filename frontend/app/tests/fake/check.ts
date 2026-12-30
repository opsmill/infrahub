import type { getValidatorDetailsFromApi } from "@/entities/diff/api/get-validator-details-from-api";
import type { CheckItem } from "@/entities/diff/domain/use-cases/get-validator-details";
import type { ValidatorItem } from "@/entities/diff/domain/use-cases/get-validators";

type ArtifactValidator = Extract<ValidatorItem, { __typename: "CoreArtifactValidator" }>;
type OtherValidator = Exclude<ValidatorItem, { __typename: "CoreArtifactValidator" }>;
type ArtifactCheck = Extract<CheckItem, { __typename: "CoreArtifactCheck" }>;

export function generateArtifactValidator(
  overrides: Partial<ArtifactValidator> = {}
): ArtifactValidator {
  return {
    __typename: "CoreArtifactValidator",
    id: "artifact-validator",
    display_label: "Artifact Validator: Startup Config",
    conclusion: { value: "failure" },
    state: { value: "completed" },
    started_at: { value: "2026-01-01T00:00:00Z" },
    completed_at: { value: "2026-01-01T00:00:01Z" },
    checks: { count: 10 },
    failed_checks: { count: 2 },
    unknown_checks: { count: 0 },
    definition: {
      node: {
        __typename: "CoreArtifactDefinition",
        id: "artifact-definition",
        display_label: "startup_config",
        artifact_name: { value: "startup_config" },
      },
    },
    ...overrides,
  };
}

export function generateOtherValidator(
  __typename: OtherValidator["__typename"],
  overrides: Partial<Omit<OtherValidator, "__typename">> = {}
): OtherValidator {
  return {
    __typename,
    ...(__typename === "CoreRepositoryValidator" ? { git_conflicts: { count: 0 } } : {}),
    id: `${__typename}-validator`,
    display_label: `${__typename} check`,
    conclusion: { value: "success" },
    state: { value: "completed" },
    started_at: { value: "2026-01-01T00:00:00Z" },
    completed_at: { value: "2026-01-01T00:00:01Z" },
    checks: { count: 1 },
    failed_checks: { count: 0 },
    unknown_checks: { count: 0 },
    ...overrides,
  };
}

export function generateArtifactCheck(overrides: Partial<ArtifactCheck> = {}): ArtifactCheck {
  return {
    __typename: "CoreArtifactCheck",
    id: "artifact-check",
    display_label: "Artifact check",
    name: { value: "startup_config: leaf-01" },
    message: null,
    conclusion: { value: "success" },
    kind: { value: "ArtifactDefinition" },
    origin: null,
    created_at: null,
    ...overrides,
  };
}

export function generateGeneratorCheck(overrides: Partial<ArtifactCheck> = {}): CheckItem {
  return {
    ...generateArtifactCheck({
      id: "generator-check",
      name: { value: "dc_fabric_topology: leaf-01" },
      kind: { value: "GeneratorDefinition" },
      ...overrides,
    }),
    __typename: "CoreGeneratorCheck",
  };
}

export function generateUserCheck(overrides: Partial<ArtifactCheck> = {}): CheckItem {
  return {
    ...generateArtifactCheck({
      id: "user-check",
      name: { value: "naming: leaf-01" },
      kind: { value: "CheckDefinition" },
      ...overrides,
    }),
    __typename: "CoreStandardCheck",
  };
}

export function generateValidatorDetails({
  validatorId,
  checks,
}: {
  validatorId: string;
  checks: CheckItem[];
}): Awaited<ReturnType<typeof getValidatorDetailsFromApi>> {
  return {
    data: {
      CoreValidator: {
        edges: [
          {
            node: {
              id: validatorId,
              checks: { count: checks.length, edges: checks.map((node) => ({ node })) },
            },
          },
        ],
      },
    },
  };
}
