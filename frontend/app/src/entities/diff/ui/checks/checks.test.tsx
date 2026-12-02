import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { getValidatorDetailsFromApi } from "@/entities/diff/api/get-validator-details-from-api";
import { getValidatorsFromApi } from "@/entities/diff/api/get-validators-from-api";
import { runCheckFromApi } from "@/entities/diff/api/run-check-from-api";

import { render } from "../../../../../tests/components/render";
import {
  generateArtifactCheck,
  generateArtifactValidator,
  generateOtherValidator,
  generateValidatorDetails,
} from "../../../../../tests/fake/check";
import { Checks } from "./checks";
import type { CheckItem, ValidatorItem } from "./checks-model";

vi.mock("@/entities/diff/api/get-validators-from-api");
vi.mock("@/entities/diff/api/get-validator-details-from-api");
vi.mock("@/entities/diff/api/run-check-from-api");
vi.mock("@/entities/authentication/ui/auth-provider");

const PROPOSED_CHANGE_ID = "proposed-change-1";

const givenValidators = (validators: ValidatorItem[]) => {
  vi.mocked(getValidatorsFromApi).mockResolvedValue({
    data: { CoreValidator: { edges: validators.map((node) => ({ node })) } },
  });
};

const givenChecks = (checks: CheckItem[]) => {
  vi.mocked(getValidatorDetailsFromApi).mockImplementation(async ({ ids }) =>
    generateValidatorDetails({ validatorId: ids?.[0] ?? "", checks })
  );
};

beforeEach(() => {
  vi.mocked(useAuth).mockReturnValue({ isAuthenticated: true } as ReturnType<typeof useAuth>);
  vi.mocked(runCheckFromApi).mockResolvedValue({
    data: { CoreProposedChangeRunCheck: { ok: true } },
  });
  givenChecks([]);
});

afterEach(() => {
  vi.resetAllMocks();
  window.history.replaceState(null, "", window.location.pathname);
});

describe("CI Pipeline tab", () => {
  test("lists the categories the proposed change has checks of, and always System checks", async () => {
    // GIVEN
    givenValidators([generateArtifactValidator()]);

    // WHEN
    const component = await render(<Checks proposedChangeId={PROPOSED_CHANGE_ID} />);

    // THEN
    await expect.element(component.getByRole("heading", { name: "Artifacts" })).toBeVisible();
    await expect.element(component.getByRole("heading", { name: "System checks" })).toBeVisible();
    await expect.element(component.getByText("Not run yet.")).toBeVisible();
    expect(component.getByRole("heading", { name: "Generators" }).query()).toBeNull();
  });

  test("shows 5 rows of a category, then a link that names how many failed checks it hides", async () => {
    // GIVEN
    const passed = Array.from({ length: 6 }, (_, i) =>
      generateArtifactValidator({
        id: `passed-${i}`,
        conclusion: { value: "success" },
        failed_checks: { count: 0 },
        definition: {
          node: {
            __typename: "CoreArtifactDefinition",
            id: `definition-${i}`,
            display_label: `passed_${i}`,
          },
        },
      })
    );
    const failed = generateArtifactValidator({
      id: "failed",
      failed_checks: { count: 4 },
      definition: {
        node: {
          __typename: "CoreArtifactDefinition",
          id: "definition-failed",
          display_label: "failed_one",
        },
      },
    });
    givenValidators([...passed, failed]);

    // WHEN
    const component = await render(<Checks proposedChangeId={PROPOSED_CHANGE_ID} />);

    // THEN
    await expect
      .element(component.getByRole("button", { name: "Show all 7 artifacts" }))
      .toBeVisible();
    await expect.element(component.getByRole("button", { name: /^failed_one/ })).toBeVisible();
    expect(component.getByRole("button", { name: /^passed_5/ }).query()).toBeNull();
  });

  test("retries the failed artifacts of each definition and runs the other check types that failed", async () => {
    // GIVEN
    givenValidators([
      generateArtifactValidator({ id: "artifact-1", failed_checks: { count: 2 } }),
      generateOtherValidator("CoreGeneratorValidator", {
        id: "generator-1",
        conclusion: { value: "failure" },
        failed_checks: { count: 3 },
      }),
    ]);
    const component = await render(<Checks proposedChangeId={PROPOSED_CHANGE_ID} />);

    // WHEN
    await component.getByRole("button", { name: "Retry 5 failed checks" }).click();

    // THEN
    await expect
      .poll(() => vi.mocked(runCheckFromApi).mock.calls.map(([variables]) => variables))
      .toEqual([
        {
          proposedChangeId: PROPOSED_CHANGE_ID,
          checkType: "ARTIFACT",
          validatorId: "artifact-1",
          retryFailedOnly: true,
        },
        { proposedChangeId: PROPOSED_CHANGE_ID, checkType: "GENERATOR" },
      ]);
  });

  test("retries one failed artifact from its card", async () => {
    // GIVEN
    givenValidators([generateArtifactValidator({ id: "artifact-1" })]);
    givenChecks([
      generateArtifactCheck({
        id: "check-1",
        name: { value: "startup_config: leaf-01" },
        conclusion: { value: "failure" },
      }),
    ]);
    const component = await render(<Checks proposedChangeId={PROPOSED_CHANGE_ID} />);

    // WHEN
    await component.getByRole("button", { name: "Retry leaf-01" }).click();

    // THEN
    await expect
      .poll(() => vi.mocked(runCheckFromApi).mock.calls[0]?.[0])
      .toEqual({
        proposedChangeId: PROPOSED_CHANGE_ID,
        checkType: "ARTIFACT",
        validatorId: "artifact-1",
        checkIds: ["check-1"],
        retryFailedOnly: true,
      });
  });

  test("offers no action on the check of a generator, which only runs as a whole", async () => {
    // GIVEN
    givenValidators([
      generateOtherValidator("CoreGeneratorValidator", {
        id: "generator-1",
        conclusion: { value: "failure" },
        failed_checks: { count: 1 },
      }),
    ]);
    givenChecks([
      {
        ...generateArtifactCheck({ id: "generator-check", conclusion: { value: "failure" } }),
        __typename: "CoreGeneratorCheck",
      },
    ]);

    // WHEN
    const component = await render(<Checks proposedChangeId={PROPOSED_CHANGE_ID} />);

    // THEN
    await expect.element(component.getByText("startup_config: leaf-01")).toBeVisible();
    expect(
      component.getByRole("button", { name: "Retry startup_config: leaf-01" }).query()
    ).toBeNull();
  });

  test("disables Run all for a visitor who is not signed in", async () => {
    // GIVEN
    vi.mocked(useAuth).mockReturnValue({ isAuthenticated: false } as ReturnType<typeof useAuth>);
    givenValidators([generateArtifactValidator()]);

    // WHEN
    const component = await render(<Checks proposedChangeId={PROPOSED_CHANGE_ID} />);

    // THEN
    await expect
      .element(component.getByRole("button", { name: "Run all checks again" }))
      .toHaveAttribute("aria-disabled", "true");
    await expect.element(component.getByText("Sign in to run checks.")).toBeVisible();
  });
});
