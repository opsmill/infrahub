import { useQueryClient } from "@tanstack/react-query";
import React from "react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { getValidatorDetailsFromApi } from "@/entities/diff/api/get-validator-details-from-api";
import { getValidatorsFromApi } from "@/entities/diff/api/get-validators-from-api";
import { runCheckFromApi } from "@/entities/diff/api/run-check-from-api";
import type { CheckItem } from "@/entities/diff/domain/use-cases/get-validator-details";
import type { ValidatorItem } from "@/entities/diff/domain/use-cases/get-validators";
import { proposedChangeValidatorsKeys } from "@/entities/diff/ui/queries/diff.query-keys";

import { render } from "../../../../../tests/components/render";
import { initPointerTracking } from "../../../../../tests/components/utils";
import {
  generateArtifactCheck,
  generateArtifactValidator,
  generateGeneratorCheck,
  generateOtherValidator,
  generateUserCheck,
  generateValidatorDetails,
} from "../../../../../tests/fake/check";
import { Checks } from "./checks";

vi.mock("@/entities/diff/api/get-validators-from-api");
vi.mock("@/entities/diff/api/get-validator-details-from-api");
vi.mock("@/entities/diff/api/run-check-from-api");
// The factory's implementation survives the reset after each test, for renders that finish after it.
vi.mock("@/entities/authentication/ui/auth-provider", () => ({
  useAuth: vi.fn(() => ({ isAuthenticated: true })),
}));

const PROPOSED_CHANGE_ID = "proposed-change-1";

const validatorsResponse = (validators: ValidatorItem[]) => ({
  data: { CoreValidator: { edges: validators.map((node) => ({ node })) } },
});

const givenValidators = (validators: ValidatorItem[]) => {
  vi.mocked(getValidatorsFromApi).mockResolvedValue(validatorsResponse(validators));
};

const givenChecks = (checks: CheckItem[]) => {
  vi.mocked(getValidatorDetailsFromApi).mockImplementation(async ({ ids }) =>
    generateValidatorDetails({ validatorId: ids?.[0] ?? "", checks })
  );
};

const definition = (id: string, name: string) => ({
  node: {
    __typename: "CoreArtifactDefinition" as const,
    id,
    display_label: name,
    artifact_name: { value: name },
  },
});

const sentRequests = () => vi.mocked(runCheckFromApi).mock.calls.map(([variables]) => variables);

/** Stands in for the query cache dropping the checks of a tab left closed for longer than the cache keeps them. */
function DropCachedValidators() {
  const queryClient = useQueryClient();
  React.useEffect(() => {
    queryClient.removeQueries({
      queryKey: proposedChangeValidatorsKeys.allWithinProposedChange(PROPOSED_CHANGE_ID),
    });
  }, [queryClient]);
  return null;
}

const renderChecks = (isProposedChangeOpen = true) =>
  render(
    <Checks proposedChangeId={PROPOSED_CHANGE_ID} isProposedChangeOpen={isProposedChangeOpen} />
  );

beforeEach(() => {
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
    const component = await renderChecks();

    // THEN
    await expect.element(component.getByRole("heading", { name: "Artifacts" })).toBeVisible();
    await expect.element(component.getByRole("heading", { name: "System checks" })).toBeVisible();
    await expect.element(component.getByText("Not run yet.")).toBeVisible();
    expect(component.getByRole("heading", { name: "Generators" }).query()).toBeNull();
  });

  test("lists failed definitions first and names the failed checks that Show all hides", async () => {
    // GIVEN
    const passed = Array.from({ length: 5 }, (_, i) =>
      generateArtifactValidator({
        id: `passed-${i}`,
        conclusion: { value: "success" },
        failed_checks: { count: 0 },
        definition: definition(`definition-${i}`, `passed_${i}`),
      })
    );
    const failed = Array.from({ length: 6 }, (_, i) =>
      generateArtifactValidator({
        id: `failed-${i}`,
        failed_checks: { count: 3 },
        definition: definition(`definition-failed-${i}`, `failed_${i}`),
      })
    );
    window.history.replaceState(null, "", "?validator=passed-0");
    givenValidators([...passed, ...failed]);

    // WHEN
    const component = await renderChecks();

    // THEN
    await expect
      .element(
        component.getByRole("button", {
          name: "Show all 11 artifacts · 3 failed checks hidden",
          exact: true,
        })
      )
      .toBeVisible();
    await expect.element(component.getByRole("button", { name: /^failed_4/ })).toBeVisible();
    expect(component.getByRole("button", { name: /^failed_5/ }).query()).toBeNull();
    await expect.element(component.getByRole("button", { name: /^passed_0/ })).toBeVisible();
  });

  test("counts the failed checks of each category in the summary", async () => {
    // GIVEN
    givenValidators([
      generateArtifactValidator({ failed_checks: { count: 2 } }),
      generateOtherValidator("CoreGeneratorValidator", {
        conclusion: { value: "failure" },
        failed_checks: { count: 3 },
      }),
    ]);

    // WHEN
    const component = await renderChecks();

    // THEN
    await expect.element(component.getByText("5 checks failed")).toBeVisible();
    await expect.element(component.getByText("Artifacts: 2, Generators: 3")).toBeVisible();
  });

  test("retries only the failed artifacts from the summary, not the other check types that failed", async () => {
    // GIVEN
    givenValidators([
      generateArtifactValidator({ id: "artifact-1", failed_checks: { count: 2 } }),
      generateOtherValidator("CoreGeneratorValidator", {
        id: "generator-1",
        conclusion: { value: "failure" },
        failed_checks: { count: 3 },
      }),
    ]);
    const component = await renderChecks();

    // WHEN
    await component.getByRole("button", { name: "Retry 2 failed artifacts" }).click();

    // THEN
    await expect.poll(sentRequests).toEqual([
      {
        proposedChangeId: PROPOSED_CHANGE_ID,
        checkType: "ARTIFACT",
        validatorId: "artifact-1",
        retryFailedOnly: true,
      },
    ]);
  });

  test("says in the tooltip of the summary Retry that it retries only the failed artifacts", async () => {
    // GIVEN
    givenValidators([generateArtifactValidator({ failed_checks: { count: 2 } })]);
    const component = await renderChecks();

    // WHEN
    await initPointerTracking(component.locator);
    await component.getByRole("button", { name: "Retry 2 failed artifacts" }).hover();

    // THEN
    await expect
      .element(
        component.getByRole("tooltip", {
          name: "Renders only the failed artifacts again. To run other checks again, use Run all.",
        })
      )
      .toBeVisible();
  });

  test("offers only Run all Generator checks in the menu of failed Generators", async () => {
    // GIVEN
    givenValidators([
      generateOtherValidator("CoreGeneratorValidator", {
        id: "generator-1",
        display_label: "Generator: dc_fabric",
        conclusion: { value: "failure" },
        failed_checks: { count: 3 },
      }),
    ]);
    const component = await renderChecks();

    // WHEN
    await component.getByRole("button", { name: "Actions for Generators" }).click();

    // THEN
    await expect
      .element(component.getByRole("menuitem", { name: /^Run all Generator checks/ }))
      .toBeVisible();
    expect(component.getByRole("menuitem", { name: /^Retry/ }).query()).toBeNull();
    expect(
      component
        .getByTestId("checks-summary")
        .getByRole("button", { name: /^Retry/ })
        .query()
    ).toBeNull();
  });

  test("offers no retry for a failed user-defined check and no action on its checks", async () => {
    // GIVEN
    givenValidators([
      generateOtherValidator("CoreUserValidator", {
        id: "user-1",
        display_label: "Check: naming",
        conclusion: { value: "failure" },
        failed_checks: { count: 1 },
      }),
    ]);
    givenChecks([generateUserCheck({ conclusion: { value: "failure" } })]);
    const component = await renderChecks();
    await expect.element(component.getByText("naming: leaf-01")).toBeVisible();

    // WHEN
    await component.getByRole("button", { name: "Actions for naming" }).first().click();

    // THEN
    await expect
      .element(component.getByRole("menuitem", { name: /^Run all user-defined checks/ }))
      .toBeVisible();
    expect(component.getByRole("menuitem", { name: /^Retry/ }).query()).toBeNull();
    expect(component.getByRole("button", { name: /^(Retry|Render) naming/ }).query()).toBeNull();
  });

  test("runs all user-defined checks from the menu of one of them, as one request of that type", async () => {
    // GIVEN
    givenValidators([
      generateOtherValidator("CoreUserValidator", { id: "user-1", display_label: "Check: naming" }),
    ]);
    const component = await renderChecks();
    await component.getByRole("button", { name: "Actions for naming" }).first().click();
    const run = component.getByRole("menuitem", { name: /^Run all user-defined checks/ });
    await expect
      .element(
        run.getByText(
          "Runs every user-defined check that this branch affects, not only this one, and can remove the results of checks that it no longer selects"
        )
      )
      .toBeVisible();

    // WHEN
    await run.click();

    // THEN
    await expect
      .poll(sentRequests)
      .toEqual([{ proposedChangeId: PROPOSED_CHANGE_ID, checkType: "USER" }]);
    await expect
      .element(component.getByText("Running all user-defined checks again."))
      .toBeVisible();
  });

  test("names the action that runs again a user-defined check that failed to run", async () => {
    // GIVEN
    givenValidators([
      generateOtherValidator("CoreUserValidator", {
        id: "user-1",
        display_label: "Check: naming",
        conclusion: { value: "failure" },
        failed_checks: { count: 0 },
      }),
    ]);

    // WHEN
    const component = await renderChecks();

    // THEN
    await expect
      .element(
        component.getByText(
          "This check failed without recording a result. Run all user-defined checks in its menu runs it again."
        )
      )
      .toBeVisible();
    await expect
      .element(
        component
          .getByTestId("checks-summary")
          .getByText("Run all user-defined checks in its menu runs it again")
      )
      .toBeVisible();
  });

  test("keeps Run all system checks available while a user-defined check runs", async () => {
    // GIVEN
    givenValidators([
      generateOtherValidator("CoreUserValidator", {
        id: "user-1",
        display_label: "Check: naming",
        state: { value: "in_progress" },
      }),
      generateOtherValidator("CoreRepositoryValidator", {
        id: "repository-1",
        display_label: "Repository Validator: infra-repo",
      }),
    ]);
    const component = await renderChecks();

    // WHEN
    await component.getByRole("button", { name: "Actions for System checks" }).click();

    // THEN
    const run = component.getByRole("menuitem", { name: /^Run all system checks/ });
    await expect
      .element(
        run.getByText(
          "Runs the data integrity and repository checks again, and the repository tests that this group lists"
        )
      )
      .toBeVisible();
    await expect.element(run).not.toHaveAttribute("aria-disabled", "true");
  });

  test("runs every check type of System checks from the category menu", async () => {
    // GIVEN
    givenValidators([generateOtherValidator("CoreDataValidator", { id: "data-1" })]);
    const component = await renderChecks();
    await component.getByRole("button", { name: "Actions for System checks" }).click();

    // WHEN
    await component.getByRole("menuitem", { name: /^Run all system checks/ }).click();

    // THEN
    await expect.poll(sentRequests).toEqual([
      { proposedChangeId: PROPOSED_CHANGE_ID, checkType: "DATA" },
      { proposedChangeId: PROPOSED_CHANGE_ID, checkType: "REPOSITORY" },
    ]);
  });

  test("names only accepted system checks when one request is refused", async () => {
    // GIVEN
    givenValidators([generateOtherValidator("CoreDataValidator")]);
    vi.mocked(runCheckFromApi).mockResolvedValueOnce({
      data: { CoreProposedChangeRunCheck: { ok: false } },
    });
    const component = await renderChecks();
    await component.getByRole("button", { name: "Actions for System checks" }).click();

    // WHEN
    await component.getByRole("menuitem", { name: /^Run all system checks/ }).click();

    // THEN
    await expect.element(component.getByText(/DATA: The server did not accept/)).toBeVisible();
    await expect.element(component.getByText("Running all repository checks again.")).toBeVisible();
    await expect.element(component.getByRole("link", { name: "View the tasks" })).toBeVisible();
    expect(component.getByText("Running all system checks again.").query()).toBeNull();
  });

  test("runs the repository tests again from their own menu with the tests check type", async () => {
    // GIVEN
    givenValidators([
      generateOtherValidator("CoreRepositoryValidator", {
        id: "tests-1",
        display_label: "Repository Tests Validator",
      }),
    ]);
    const component = await renderChecks();
    await component
      .getByRole("button", { name: "Actions for Repository Tests Validator" })
      .first()
      .click();

    // WHEN
    await component.getByRole("menuitem", { name: /^Run all repository tests/ }).click();

    // THEN
    await expect
      .poll(sentRequests)
      .toEqual([{ proposedChangeId: PROPOSED_CHANGE_ID, checkType: "TEST" }]);
  });

  test("runs the repository tests too when System checks lists them", async () => {
    // GIVEN
    givenValidators([
      generateOtherValidator("CoreDataValidator", { id: "data-1" }),
      generateOtherValidator("CoreRepositoryValidator", {
        id: "tests-1",
        display_label: "Repository Tests Validator",
      }),
    ]);
    const component = await renderChecks();
    await component.getByRole("button", { name: "Actions for System checks" }).click();

    // WHEN
    await component.getByRole("menuitem", { name: /^Run all system checks/ }).click();

    // THEN
    await expect.poll(sentRequests).toEqual([
      { proposedChangeId: PROPOSED_CHANGE_ID, checkType: "DATA" },
      { proposedChangeId: PROPOSED_CHANGE_ID, checkType: "REPOSITORY" },
      { proposedChangeId: PROPOSED_CHANGE_ID, checkType: "TEST" },
    ]);
  });

  test("renders the artifacts of one definition again once the engineer confirms", async () => {
    // GIVEN
    givenValidators([
      generateArtifactValidator({
        id: "artifact-1",
        definition: definition("definition-1", "startup_config"),
      }),
    ]);
    const component = await renderChecks();
    await component
      .getByRole("region", { name: "startup_config" })
      .getByRole("button", { name: "Actions for startup_config" })
      .click();
    await component.getByRole("menuitem", { name: /^Run all/ }).click();

    // WHEN
    await component.getByRole("button", { name: "Render artifacts" }).click();

    // THEN
    await expect
      .poll(sentRequests)
      .toEqual([
        { proposedChangeId: PROPOSED_CHANGE_ID, checkType: "ARTIFACT", validatorId: "artifact-1" },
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
    const component = await renderChecks();

    // WHEN
    await component.getByRole("button", { name: "Retry leaf-01" }).click();

    // THEN
    await expect.poll(sentRequests).toEqual([
      {
        proposedChangeId: PROPOSED_CHANGE_ID,
        checkType: "ARTIFACT",
        validatorId: "artifact-1",
        checkIds: ["check-1"],
        retryFailedOnly: true,
      },
    ]);
  });

  test("renders one passed artifact again from its card", async () => {
    // GIVEN
    givenValidators([generateArtifactValidator({ id: "artifact-1" })]);
    givenChecks([
      generateArtifactCheck({ id: "check-2", name: { value: "startup_config: leaf-02" } }),
    ]);
    const component = await renderChecks();

    // WHEN
    await component.getByRole("button", { name: "Render leaf-02 again" }).click();

    // THEN
    await expect.poll(sentRequests).toEqual([
      {
        proposedChangeId: PROPOSED_CHANGE_ID,
        checkType: "ARTIFACT",
        validatorId: "artifact-1",
        checkIds: ["check-2"],
      },
    ]);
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
    givenChecks([generateGeneratorCheck({ conclusion: { value: "failure" } })]);

    // WHEN
    const component = await renderChecks();

    // THEN
    await expect.element(component.getByText("dc_fabric_topology: leaf-01")).toBeVisible();
    expect(
      component.getByRole("button", { name: /^(Retry|Render) dc_fabric_topology/ }).query()
    ).toBeNull();
  });

  test("loads the page of checks that the URL names for the selected validator", async () => {
    // GIVEN
    window.history.replaceState(
      null,
      "",
      `?validator=artifact-1&validator-checks-artifact-1=${encodeURIComponent('{"limit":10,"offset":10}')}`
    );
    givenValidators([generateArtifactValidator({ id: "artifact-1", checks: { count: 30 } })]);

    // WHEN
    await renderChecks();

    // THEN
    await expect
      .poll(() => vi.mocked(getValidatorDetailsFromApi).mock.calls[0]?.[0])
      .toEqual({ ids: ["artifact-1"], checksOffset: 10, checksLimit: 10 });
  });

  test("disables Run all for a visitor who is not signed in, and says why", async () => {
    // GIVEN
    vi.mocked(useAuth).mockReturnValue({ isAuthenticated: false } as ReturnType<typeof useAuth>);
    givenValidators([generateArtifactValidator()]);

    // WHEN
    const component = await renderChecks();

    // THEN
    await expect
      .element(component.getByRole("button", { name: "Run all checks again" }))
      .toHaveAttribute("aria-disabled", "true");
    await expect.element(component.getByText("Artifacts: 2 · Sign in to run checks")).toBeVisible();
  });

  test("disables Run all on a proposed change that is not open, and says why", async () => {
    // GIVEN
    givenValidators([generateArtifactValidator()]);

    // WHEN
    const component = await renderChecks(false);

    // THEN
    await expect
      .element(component.getByRole("button", { name: "Run all checks again" }))
      .toHaveAttribute("aria-disabled", "true");
    await expect
      .element(component.getByText("Artifacts: 2 · Only an open proposed change can run checks"))
      .toBeVisible();
  });

  test("disables the other Retry buttons of a definition until the backend starts the first retry", async () => {
    // GIVEN
    givenValidators([generateArtifactValidator({ id: "artifact-1" })]);
    givenChecks([
      generateArtifactCheck({
        id: "check-1",
        name: { value: "startup_config: leaf-01" },
        conclusion: { value: "failure" },
      }),
      generateArtifactCheck({
        id: "check-2",
        name: { value: "startup_config: leaf-02" },
        conclusion: { value: "failure" },
      }),
    ]);
    const component = await renderChecks();

    // WHEN
    await component.getByRole("button", { name: "Retry leaf-01" }).click();

    // THEN
    await expect
      .element(component.getByRole("button", { name: "Retry leaf-02" }))
      .toHaveAttribute("aria-disabled", "true");
  });

  test("asks to wait, not that nothing failed, while the failed artifacts of a definition render again", async () => {
    // GIVEN
    givenValidators([
      generateArtifactValidator({
        state: { value: "in_progress" },
        failed_checks: { count: 2 },
        unknown_checks: { count: 2 },
      }),
    ]);
    const component = await renderChecks();

    // WHEN
    await component.getByRole("button", { name: "Actions for Artifacts" }).click();

    // THEN
    await expect
      .element(
        component
          .getByRole("menuitem", { name: /^Retry failed/ })
          .getByText("Wait for the current run to finish")
      )
      .toBeVisible();
  });

  test("counts in the Retry of a category only the failures of definitions that can retry now", async () => {
    // GIVEN
    givenValidators([
      generateArtifactValidator({ id: "artifact-1", failed_checks: { count: 2 } }),
      generateArtifactValidator({
        id: "artifact-2",
        state: { value: "in_progress" },
        failed_checks: { count: 3 },
      }),
    ]);
    const component = await renderChecks();

    // WHEN
    await component.getByRole("button", { name: "Actions for Artifacts" }).click();

    // THEN
    await expect
      .element(component.getByRole("menuitem", { name: /^Retry 2 failed/ }))
      .toBeVisible();
  });

  test("says the requested checks are starting after Run all on a proposed change that has none yet", async () => {
    // GIVEN
    givenValidators([]);
    const component = await renderChecks();

    // WHEN
    await component.getByRole("button", { name: "Run all checks again" }).click();

    // THEN
    await expect
      .poll(sentRequests)
      .toEqual([{ proposedChangeId: PROPOSED_CHANGE_ID, checkType: "ALL" }]);
    await expect.element(component.getByText("Starting the requested checks…")).toBeVisible();
  });

  test("shows the retried artifact as running once its definition runs, although its last result failed", async () => {
    // GIVEN
    const validator = generateArtifactValidator({
      id: "artifact-1",
      definition: definition("definition-1", "startup_config"),
    });
    givenValidators([validator]);
    givenChecks([
      generateArtifactCheck({
        id: "check-1",
        name: { value: "startup_config: leaf-01" },
        conclusion: { value: "failure" },
      }),
    ]);
    const component = await renderChecks();
    await component.getByRole("button", { name: "Retry leaf-01" }).click();

    // WHEN
    givenValidators([{ ...validator, state: { value: "in_progress" } }]);

    // THEN
    await expect.element(component.getByText("Running…", { exact: true })).toBeVisible();
  });

  test("counts the passed checks of every validator, not the validators, when all passed", async () => {
    // GIVEN
    const passed = { conclusion: { value: "success" }, failed_checks: { count: 0 } };
    givenValidators([
      generateArtifactValidator({ ...passed, id: "artifact-1", checks: { count: 10 } }),
      generateArtifactValidator({ ...passed, id: "artifact-2", checks: { count: 4 } }),
    ]);

    // WHEN
    const component = await renderChecks();

    // THEN
    await expect.element(component.getByText("All 14 checks passed")).toBeVisible();
  });

  test("shows the definition as starting while the retry of one of its artifacts is still being sent", async () => {
    // GIVEN
    vi.mocked(runCheckFromApi).mockReturnValue(new Promise(() => {}));
    givenValidators([
      generateArtifactValidator({
        id: "artifact-1",
        definition: definition("definition-1", "startup_config"),
      }),
    ]);
    givenChecks([
      generateArtifactCheck({
        id: "check-1",
        name: { value: "startup_config: leaf-01" },
        conclusion: { value: "failure" },
      }),
    ]);
    const component = await renderChecks();

    // WHEN
    await component.getByRole("button", { name: "Retry leaf-01" }).click();

    // THEN
    await expect
      .element(component.getByRole("button", { name: /^startup_config/ }).getByText("Starting…"))
      .toBeVisible();
  });

  test("forgets a retry that the backend refuses, so the artifact can be retried again", async () => {
    // GIVEN
    vi.mocked(runCheckFromApi).mockRejectedValue(new Error("refused"));
    givenValidators([generateArtifactValidator({ id: "artifact-1" })]);
    givenChecks([
      generateArtifactCheck({
        id: "check-1",
        name: { value: "startup_config: leaf-01" },
        conclusion: { value: "failure" },
      }),
    ]);
    const component = await renderChecks();

    // WHEN
    await component.getByRole("button", { name: "Retry leaf-01" }).click();

    // THEN
    await expect.poll(sentRequests).toHaveLength(1);
    await expect.element(component.getByText(/Could not start checks.*refused/)).toBeVisible();
    expect(component.getByRole("link", { name: "View the tasks" }).query()).toBeNull();
    await expect
      .element(component.getByRole("button", { name: "Retry leaf-01" }))
      .not.toHaveAttribute("aria-disabled", "true");
    expect(component.getByText("Queued").query()).toBeNull();
  });

  test("disables the summary Retry once the failed artifacts are requested again, until they render", async () => {
    // GIVEN
    givenValidators([generateArtifactValidator({ failed_checks: { count: 2 } })]);
    const component = await renderChecks();

    // WHEN
    await component.getByRole("button", { name: "Retry 2 failed artifacts" }).click();

    // THEN
    await expect.poll(sentRequests).toHaveLength(1);
    await expect
      .element(component.getByTestId("checks-summary").getByRole("button", { name: /^Retry/ }))
      .toHaveAttribute("aria-disabled", "true");
  });

  test("shows the result of each artifact of a definition that renders again, not a running state", async () => {
    // GIVEN
    const validator = generateArtifactValidator({
      id: "artifact-1",
      definition: definition("definition-1", "startup_config"),
    });
    givenValidators([validator]);
    givenChecks([
      generateArtifactCheck({
        id: "check-1",
        name: { value: "startup_config: leaf-01" },
        conclusion: { value: "success" },
      }),
    ]);
    const component = await renderChecks();
    await component
      .getByRole("region", { name: "startup_config" })
      .getByRole("button", { name: "Actions for startup_config" })
      .click();
    await component.getByRole("menuitem", { name: /^Run all/ }).click();
    await component.getByRole("button", { name: "Render artifacts" }).click();

    // WHEN
    givenValidators([{ ...validator, state: { value: "in_progress" } }]);

    // THEN
    await expect
      .element(component.getByRole("button", { name: /^startup_config/ }).getByText("Running"))
      .toBeVisible();
    await expect.element(component.getByText("Queued")).not.toBeInTheDocument();
    expect(component.getByText("Running…", { exact: true }).query()).toBeNull();
  });

  test("disables Run all of a category while one of its checks runs, so a second run does not reset it", async () => {
    // GIVEN
    givenValidators([
      generateArtifactValidator({ id: "artifact-1", state: { value: "in_progress" } }),
    ]);
    const component = await renderChecks();

    // WHEN
    await component.getByRole("button", { name: "Actions for Artifacts" }).click();

    // THEN
    await expect
      .element(
        component
          .getByRole("menuitem", { name: /^Run all artifact checks/ })
          .getByText("Wait for the current run to finish")
      )
      .toBeVisible();
  });

  test("disables Run all of a validator while another validator of its check type runs, which the run would reset", async () => {
    // GIVEN
    givenValidators([
      generateOtherValidator("CoreGeneratorValidator", {
        id: "generator-a",
        display_label: "Generator: dc_fabric",
      }),
      generateOtherValidator("CoreGeneratorValidator", {
        id: "generator-b",
        display_label: "Generator: pop",
        state: { value: "in_progress" },
      }),
    ]);
    const component = await renderChecks();

    // WHEN
    await component.getByRole("button", { name: "Actions for dc_fabric" }).first().click();

    // THEN
    await expect
      .element(
        component
          .getByRole("menuitem", { name: /^Run all Generator checks/ })
          .getByText("Wait for the current run to finish")
      )
      .toBeVisible();
  });

  test("omits deprecated schema validators from System checks", async () => {
    // GIVEN
    const data = generateOtherValidator("CoreDataValidator", { display_label: "Data Integrity" });
    vi.mocked(getValidatorsFromApi).mockResolvedValue({
      data: {
        CoreValidator: {
          edges: [
            { node: data },
            {
              node: {
                ...data,
                id: "schema-validator",
                __typename: "CoreSchemaValidator",
                display_label: "Schema Integrity",
              },
            },
          ],
        },
      },
    });

    // WHEN
    const component = await renderChecks();

    // THEN
    const systemChecks = component.getByRole("region", { name: "System checks" });
    await expect.element(systemChecks.getByText("Data Integrity")).toBeVisible();
    expect(systemChecks.getByText("Schema Integrity").query()).toBeNull();
  });

  test("lists a validator of a type this page does not know under System checks, without actions", async () => {
    // GIVEN
    const future = {
      ...generateOtherValidator("CoreDataValidator", {
        display_label: "Future check",
        conclusion: { value: "failure" },
        failed_checks: { count: 1 },
      }),
      id: "future-validator",
      __typename: "CoreFutureValidator",
    } as unknown as ValidatorItem;
    givenValidators([future]);
    const component = await renderChecks();
    const systemChecks = component.getByRole("region", { name: "System checks" });

    // WHEN
    await component.getByRole("button", { name: "Actions for Future check" }).first().click();

    // THEN
    await expect.element(systemChecks.getByText("Future check")).toBeVisible();
    await expect
      .element(
        component
          .getByRole("menuitem", { name: /^Run check/ })
          .getByText("This page cannot run this check type on its own")
      )
      .toBeVisible();
    expect(
      component
        .getByTestId("checks-summary")
        .getByRole("button", { name: /^Retry/ })
        .query()
    ).toBeNull();
    expect(sentRequests()).toEqual([]);
  });

  test("points to Run all when the only problem of Artifacts is a definition that failed to run", async () => {
    // GIVEN
    givenValidators([generateArtifactValidator({ failed_checks: { count: 0 } })]);
    const component = await renderChecks();

    // WHEN
    await component.getByRole("button", { name: "Actions for Artifacts" }).click();

    // THEN
    await expect
      .element(
        component
          .getByRole("menuitem", { name: /^Retry failed/ })
          .getByText("It recorded no failed check to retry; use Run all")
      )
      .toBeVisible();
  });

  test("shows the retried artifact as queued and its definition as starting before the backend queues them", async () => {
    // GIVEN
    givenValidators([
      generateArtifactValidator({
        id: "artifact-1",
        definition: definition("definition-1", "startup_config"),
      }),
    ]);
    givenChecks([
      generateArtifactCheck({
        id: "check-1",
        name: { value: "startup_config: leaf-01" },
        conclusion: { value: "failure" },
      }),
    ]);
    const component = await renderChecks();

    // WHEN
    await component.getByRole("button", { name: "Retry leaf-01" }).click();

    // THEN
    await expect.element(component.getByText("Queued")).toBeVisible();
    await expect
      .element(component.getByRole("button", { name: /^startup_config/ }).getByText("Starting…"))
      .toBeVisible();
  });

  test("keeps the last results and pauses the actions when a refresh of the checks fails", async () => {
    // GIVEN
    givenValidators([generateArtifactValidator({ id: "artifact-1" })]);
    const component = await renderChecks();
    await expect.element(component.getByText("2 checks failed")).toBeVisible();
    vi.mocked(getValidatorsFromApi).mockRejectedValue(new Error("network"));

    // WHEN
    await component.getByRole("button", { name: "Run all checks again" }).click();

    // THEN
    await expect
      .element(
        component.getByText(
          "The checks could not be refreshed, so the results shown can be out of date."
        )
      )
      .toBeVisible();
    await expect.element(component.getByText("2 checks failed")).toBeVisible();
    await expect
      .element(component.getByRole("button", { name: "Run all checks again" }))
      .toHaveAttribute("aria-disabled", "true");

    // WHEN
    const refresh = component.getByRole("button", { name: "Refresh", exact: true });
    // The tab keeps polling, so the checks load again only after the press, not from a poll that comes first.
    let isRefreshPressed = false;
    refresh.element().addEventListener("pointerdown", () => {
      isRefreshPressed = true;
    });
    vi.mocked(getValidatorsFromApi).mockImplementation(async () => {
      if (!isRefreshPressed) throw new Error("network");
      return validatorsResponse([generateArtifactValidator({ id: "artifact-1" })]);
    });
    await refresh.click();

    // THEN
    await expect
      .element(component.getByRole("button", { name: "Run all checks again" }))
      .not.toHaveAttribute("aria-disabled", "true");
    expect(component.getByRole("alert").query()).toBeNull();
  });

  test("pauses the actions of the cards when a refresh of their checks fails", async () => {
    // GIVEN
    givenValidators([generateArtifactValidator({ id: "artifact-1" })]);
    givenChecks([
      generateArtifactCheck({
        id: "check-1",
        name: { value: "startup_config: leaf-01" },
        conclusion: { value: "failure" },
      }),
    ]);
    const component = await renderChecks();
    await expect.element(component.getByRole("button", { name: "Retry leaf-01" })).toBeVisible();
    vi.mocked(getValidatorDetailsFromApi).mockRejectedValue(new Error("network"));

    // WHEN
    await component.getByRole("button", { name: "Run all checks again" }).click();

    // THEN
    await expect
      .element(
        component.getByText(
          "The checks of this validator could not be refreshed, so they can be out of date."
        )
      )
      .toBeVisible();
    await expect
      .element(component.getByRole("button", { name: "Retry leaf-01" }))
      .toHaveAttribute("aria-disabled", "true");
  });

  test("keeps refreshing the checks when the engineer leaves the tab and comes back before the run starts", async () => {
    // GIVEN
    givenValidators([generateArtifactValidator({ id: "artifact-1" })]);
    const component = await renderChecks();
    await component.getByRole("button", { name: "Run all checks again" }).click();
    await expect.poll(() => sentRequests().length).toBe(1);

    // WHEN
    await component.rerender(<div />);
    vi.mocked(getValidatorsFromApi).mockClear();
    await component.rerender(
      <Checks proposedChangeId={PROPOSED_CHANGE_ID} isProposedChangeOpen={true} />
    );

    // THEN
    await expect
      .poll(() => vi.mocked(getValidatorsFromApi).mock.calls.length, { timeout: 5000 })
      .toBeGreaterThan(1);
  });

  test("keeps Run all of a definition unavailable when the engineer leaves the tab and comes back before the run starts", async () => {
    // GIVEN
    givenValidators([
      generateArtifactValidator({
        id: "artifact-1",
        definition: definition("definition-1", "startup_config"),
      }),
    ]);
    const component = await renderChecks();
    const openMenu = () =>
      component
        .getByRole("region", { name: "startup_config" })
        .getByRole("button", { name: "Actions for startup_config" })
        .click();
    await openMenu();
    await component.getByRole("menuitem", { name: /^Run all/ }).click();
    await component.getByRole("button", { name: "Render artifacts" }).click();
    await expect.poll(() => sentRequests().length).toBe(1);

    // WHEN
    await component.rerender(<div />);
    await component.rerender(
      <Checks proposedChangeId={PROPOSED_CHANGE_ID} isProposedChangeOpen={true} />
    );
    await openMenu();

    // THEN
    await expect
      .element(
        component
          .getByRole("menuitem", { name: /^Run all/ })
          .getByText("Wait for the current run to finish")
      )
      .toBeVisible();
  });

  test("keeps Run all of a definition unavailable when the engineer comes back after the checks left the cache", async () => {
    // GIVEN
    givenValidators([
      generateArtifactValidator({
        id: "artifact-1",
        definition: definition("definition-1", "startup_config"),
      }),
    ]);
    const component = await renderChecks();
    const openMenu = () =>
      component
        .getByRole("region", { name: "startup_config" })
        .getByRole("button", { name: "Actions for startup_config" })
        .click();
    await openMenu();
    await component.getByRole("menuitem", { name: /^Run all/ }).click();
    await component.getByRole("button", { name: "Render artifacts" }).click();
    await expect.poll(() => sentRequests().length).toBe(1);

    // WHEN
    await component.rerender(<DropCachedValidators />);
    await component.rerender(
      <Checks proposedChangeId={PROPOSED_CHANGE_ID} isProposedChangeOpen={true} />
    );
    await openMenu();

    // THEN
    await expect
      .element(
        component
          .getByRole("menuitem", { name: /^Run all/ })
          .getByText("Wait for the current run to finish")
      )
      .toBeVisible();
  });

  test("loads the checks again from Try again when they could not be loaded", async () => {
    // GIVEN
    vi.mocked(getValidatorsFromApi).mockRejectedValue(new Error("network"));
    const component = await renderChecks();
    await expect
      .element(component.getByText("The checks of this proposed change could not be loaded."))
      .toBeVisible();

    // WHEN
    givenValidators([generateArtifactValidator({ id: "artifact-1" })]);
    await component.getByRole("button", { name: "Try again" }).click();

    // THEN
    await expect.element(component.getByText("2 checks failed")).toBeVisible();
  });

  test("names to a screen reader the status that only the icon of a validator shows", async () => {
    // GIVEN
    givenValidators([
      generateArtifactValidator({
        id: "passed",
        conclusion: { value: "success" },
        failed_checks: { count: 0 },
        definition: definition("definition-passed", "passed_definition"),
      }),
      generateArtifactValidator({
        id: "broken",
        conclusion: { value: "failure" },
        failed_checks: { count: 0 },
        definition: definition("definition-broken", "broken_definition"),
      }),
    ]);

    // WHEN
    const component = await renderChecks();

    // THEN
    await expect
      .element(component.getByRole("button", { name: /^passed_definition\s?Passed$/ }))
      .toBeVisible();
    await expect
      .element(component.getByRole("button", { name: /^broken_definition\s?Failed to run$/ }))
      .toBeVisible();
  });
});
