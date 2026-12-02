import type { getValidatorDetailsFromApi } from "@/entities/diff/api/get-validator-details-from-api";
import type { CheckItem, ValidatorItem } from "@/entities/diff/ui/checks/checks-model";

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
    definition: {
      node: {
        __typename: "CoreArtifactDefinition",
        id: "artifact-definition",
        display_label: "startup_config",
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
    id: `${__typename}-validator`,
    display_label: `${__typename} check`,
    conclusion: { value: "success" },
    state: { value: "completed" },
    started_at: { value: "2026-01-01T00:00:00Z" },
    completed_at: { value: "2026-01-01T00:00:01Z" },
    checks: { count: 1 },
    failed_checks: { count: 0 },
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
    severity: { value: "info" },
    conclusion: { value: "success" },
    kind: { value: "ArtifactDefinition" },
    origin: null,
    created_at: null,
    ...overrides,
  };
}

export function generateValidatorDetails({
  validatorId,
  checks,
  count = checks.length,
}: {
  validatorId: string;
  checks: CheckItem[];
  count?: number;
}): Awaited<ReturnType<typeof getValidatorDetailsFromApi>> {
  return {
    data: {
      CoreValidator: {
        edges: [
          { node: { id: validatorId, checks: { count, edges: checks.map((node) => ({ node })) } } },
        ],
      },
    },
  };
}
