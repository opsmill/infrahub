import { QueryClient, QueryClientProvider, useQueryClient } from "@tanstack/react-query";
import React from "react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { getAllBranchesQueryOptions } from "@/entities/branches/ui/queries/get-branches.query";
import { getValidatorDetailsFromApi } from "@/entities/diff/api/get-validator-details-from-api";
import { getValidatorsFromApi } from "@/entities/diff/api/get-validators-from-api";
import { runCheckFromApi } from "@/entities/diff/api/run-check-from-api";
import type { CheckItem } from "@/entities/diff/domain/use-cases/get-validator-details";
import type { ValidatorItem } from "@/entities/diff/domain/use-cases/get-validators";
import {
  proposedChangeValidatorsKeys,
  requestedRunsKeys,
} from "@/entities/diff/ui/queries/diff.query-keys";
import { getBeforeMergeResultFromApi } from "@/entities/schema-changes/api/get-before-merge-result-from-api";
import { schemaChangesQueryKeys } from "@/entities/schema-changes/ui/queries/schema-change.query-keys";
import { BEFORE_MERGE_RESULT_POLL_INTERVAL_MS } from "@/entities/schema-changes/ui/queries/schema-changes.constants";

import { render } from "../../../../../tests/components/render";
import { initPointerTracking } from "../../../../../tests/components/utils";
import {
  generateBeforeMergeResultApiResult,
  generateBeforeMergeResultWire,
  generateWouldFailStepWire,
} from "../../../../../tests/fake/before-merge-result";
import { generateBranch } from "../../../../../tests/fake/branch";
import {
  generateArtifactCheck,
  generateArtifactValidator,
  generateGeneratorCheck,
  generateOtherValidator,
  generateUserCheck,
  generateValidatorDetails,
} from "../../../../../tests/fake/check";
import { deferred } from "../../../../../tests/helpers/deferred";
import { CHECKS_POLL_INTERVAL_MS, RUN_START_WINDOW_MS } from "../queries/get-validators.query";
import { useWatchPreMergeRun } from "../queries/pre-merge-run";
import { Checks } from "./checks";

vi.mock("@/entities/schema-changes/api/get-before-merge-result-from-api");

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

  test("offers Run again and Retry in the menu of a failed user-defined check, and an action on its checks", async () => {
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
    await expect
      .element(
        component
          .getByRole("menuitem", { name: /^Run again/ })
          .getByText(
            "Runs again the members of this check definition that this branch selects, including those that passed. It removes no result"
          )
      )
      .toBeVisible();
    await expect
      .element(
        component
          .getByRole("menuitem", { name: /^Retry 1 failed/ })
          .getByText("Runs again only the members whose check failed or did not finish")
      )
      .toBeVisible();
    await expect
      .element(component.getByRole("button", { name: "Retry naming: leaf-01" }))
      .toBeVisible();
  });

  test("runs one user-defined check again from its menu, as a request limited to its validator", async () => {
    // GIVEN
    givenValidators([
      generateOtherValidator("CoreUserValidator", { id: "user-1", display_label: "Check: naming" }),
    ]);
    const component = await renderChecks();
    await component.getByRole("button", { name: "Actions for naming" }).first().click();

    // WHEN
    await component.getByRole("menuitem", { name: /^Run again/ }).click();

    // THEN
    await expect
      .poll(sentRequests)
      .toEqual([
        { proposedChangeId: PROPOSED_CHANGE_ID, checkType: "USER", validatorId: "user-1" },
      ]);
    await expect.element(component.getByText("Running naming again.")).toBeVisible();
  });

  test("retries only the failed members of a user-defined check from its menu", async () => {
    // GIVEN
    givenValidators([
      generateOtherValidator("CoreUserValidator", {
        id: "user-1",
        display_label: "Check: naming",
        conclusion: { value: "failure" },
        failed_checks: { count: 2 },
      }),
    ]);
    const component = await renderChecks();
    await component.getByRole("button", { name: "Actions for naming" }).first().click();

    // WHEN
    await component.getByRole("menuitem", { name: /^Retry 2 failed/ }).click();

    // THEN
    await expect.poll(sentRequests).toEqual([
      {
        proposedChangeId: PROPOSED_CHANGE_ID,
        checkType: "USER",
        validatorId: "user-1",
        retryFailedOnly: true,
      },
    ]);
    await expect.element(component.getByText("Retrying 2 failed checks of naming.")).toBeVisible();
  });

  test("disables Retry of a user-defined check that recorded no failed result, and says to use Run again", async () => {
    // GIVEN
    givenValidators([
      generateOtherValidator("CoreUserValidator", {
        id: "user-1",
        display_label: "Check: naming",
        conclusion: { value: "failure" },
        failed_checks: { count: 0 },
      }),
    ]);
    const component = await renderChecks();

    // WHEN
    await component.getByRole("button", { name: "Actions for naming" }).first().click();

    // THEN
    const retry = component.getByRole("menuitem", { name: /^Retry failed/ });
    await expect.element(retry).toHaveAttribute("aria-disabled", "true");
    await expect
      .element(retry.getByText("It recorded no failed check to retry; use Run again"))
      .toBeVisible();
    await expect
      .element(component.getByRole("menuitem", { name: /^Run again/ }))
      .not.toHaveAttribute("aria-disabled", "true");
  });

  test("disables Run again and Retry of a user-defined check while it runs, and says to wait", async () => {
    // GIVEN
    givenValidators([
      generateOtherValidator("CoreUserValidator", {
        id: "user-1",
        display_label: "Check: naming",
        state: { value: "in_progress" },
        failed_checks: { count: 1 },
      }),
      generateOtherValidator("CoreUserValidator", {
        id: "user-2",
        display_label: "Check: vlans",
      }),
    ]);
    const component = await renderChecks();

    // WHEN
    await component.getByRole("button", { name: "Actions for naming" }).first().click();

    // THEN
    for (const name of [/^Run again/, /^Retry/]) {
      const item = component.getByRole("menuitem", { name });
      await expect.element(item).toHaveAttribute("aria-disabled", "true");
      await expect.element(item.getByText("Wait for the current run to finish")).toBeVisible();
    }
  });

  test("keeps Run again of a user-defined check available while another user-defined check runs", async () => {
    // GIVEN
    givenValidators([
      generateOtherValidator("CoreUserValidator", {
        id: "user-1",
        display_label: "Check: naming",
        state: { value: "in_progress" },
      }),
      generateOtherValidator("CoreUserValidator", { id: "user-2", display_label: "Check: vlans" }),
    ]);
    const component = await renderChecks();

    // WHEN
    await component.getByRole("button", { name: "Actions for vlans" }).first().click();

    // THEN
    await expect
      .element(component.getByRole("menuitem", { name: /^Run again/ }))
      .not.toHaveAttribute("aria-disabled", "true");
    await expect
      .element(component.getByRole("menuitem", { name: /^Run all user-defined checks/ }))
      .toHaveAttribute("aria-disabled", "true");
  });

  test("retries one failed user check from its card", async () => {
    // GIVEN
    givenValidators([
      generateOtherValidator("CoreUserValidator", {
        id: "user-1",
        display_label: "Check: naming",
        conclusion: { value: "failure" },
        failed_checks: { count: 1 },
      }),
    ]);
    givenChecks([generateUserCheck({ id: "check-1", conclusion: { value: "failure" } })]);
    const component = await renderChecks();

    // WHEN
    await component.getByRole("button", { name: "Retry naming: leaf-01" }).click();

    // THEN
    await expect.poll(sentRequests).toEqual([
      {
        proposedChangeId: PROPOSED_CHANGE_ID,
        checkType: "USER",
        validatorId: "user-1",
        checkIds: ["check-1"],
        retryFailedOnly: true,
      },
    ]);
  });

  test("runs one passed user check again from its card", async () => {
    // GIVEN
    givenValidators([
      generateOtherValidator("CoreUserValidator", { id: "user-1", display_label: "Check: naming" }),
    ]);
    givenChecks([generateUserCheck({ id: "check-2", name: { value: "naming: leaf-02" } })]);
    const component = await renderChecks();

    // WHEN
    await component.getByRole("button", { name: "Run naming: leaf-02 again" }).click();

    // THEN
    await expect.poll(sentRequests).toEqual([
      {
        proposedChangeId: PROPOSED_CHANGE_ID,
        checkType: "USER",
        validatorId: "user-1",
        checkIds: ["check-2"],
      },
    ]);
    await expect.element(component.getByText("Running naming: leaf-02 again.")).toBeVisible();
  });

  test("shows why a user-defined check failed before its full message is opened", async () => {
    // GIVEN
    givenValidators([
      generateOtherValidator("CoreUserValidator", {
        display_label: "Check: platform",
        conclusion: { value: "failure" },
        failed_checks: { count: 1 },
      }),
    ]);
    givenChecks([
      generateUserCheck({
        conclusion: { value: "failure" },
        message: {
          value: "-----------------------\nMessage: leaf-01 has no platform\nLevel: ERROR\n",
        },
      }),
    ]);

    // WHEN
    const component = await renderChecks();

    // THEN
    await expect
      .element(component.getByText("leaf-01 has no platform", { exact: true }))
      .toBeVisible();
    await expect
      .element(component.getByRole("button", { name: "Show the full message" }))
      .toBeVisible();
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
          "Runs the data integrity and repository checks again, plus pre-merge schema checks and repository tests when listed"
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
    await expect.element(component.getByText("14 checks passed")).toBeVisible();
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

function Pipeline({
  failed = false,
  showChecks = true,
}: {
  failed?: boolean;
  showChecks?: boolean;
}) {
  const client = useQueryClient();
  React.useEffect(() => {
    client.setQueryData(getAllBranchesQueryOptions().queryKey, [
      generateBranch({
        name: "feature",
        sync_with_git: true,
        status: failed ? "MERGE_FAILED" : "OPEN",
      }),
    ]);
  }, [client, failed]);
  useWatchPreMergeRun("feature", PROPOSED_CHANGE_ID);
  if (!showChecks) return null;
  return (
    <Checks
      proposedChangeId={PROPOSED_CHANGE_ID}
      isProposedChangeOpen
      sourceBranch="feature"
      destinationBranch="production"
    />
  );
}

const resultApi = vi.mocked(getBeforeMergeResultFromApi);
const setResult = (result: ReturnType<typeof generateBeforeMergeResultWire> | null) =>
  resultApi.mockResolvedValue(generateBeforeMergeResultApiResult(result));

describe("pre-merge schema checks", () => {
  test("selects failed Pre-merge schema checks before passing data and counts it once", async () => {
    givenValidators([
      generateOtherValidator("CoreDataValidator", { display_label: "Data Integrity" }),
    ]);
    setResult(generateBeforeMergeResultWire({}, [generateWouldFailStepWire()]));
    const component = await render(<Pipeline />);
    const system = component.getByRole("region", { name: "System checks" });
    const schema = system.getByRole("button", { name: /Pre-merge schema checks.*Would fail/ });
    await expect.element(schema).toHaveAttribute("aria-current", "true");
    await expect
      .element(component.getByTestId("checks-summary"))
      .toMatchTextContent("1 check failed");
    await expect
      .element(component.getByRole("img", { name: "Pre-merge schema checks: Would fail" }))
      .toBeVisible();
    await system.getByRole("button", { name: /^Data Integrity/ }).click();
    await expect.element(schema).not.toHaveAttribute("aria-current");
    await schema.click();
    await expect.element(component.getByText(/The merge into production would fail/)).toBeVisible();
  });
  test("shows anonymous viewers where to sign in without fetching the protected result", async () => {
    vi.mocked(useAuth).mockReturnValue({ isAuthenticated: false } as ReturnType<typeof useAuth>);
    givenValidators([generateOtherValidator("CoreDataValidator")]);
    const component = await render(<Pipeline />);
    await component.getByRole("button", { name: /Pre-merge schema checks.*Sign in/ }).click();
    await expect
      .element(component.getByText("Sign in to view pre-merge schema checks"))
      .toBeVisible();
    expect(resultApi).not.toHaveBeenCalled();
  });
  test("keeps a result for changed data in System checks without counting it as passed", async () => {
    givenValidators([generateOtherValidator("CoreDataValidator")]);
    setResult(generateBeforeMergeResultWire({ data_changed: true }));
    const component = await render(<Pipeline />);
    await expect
      .element(component.getByRole("button", { name: /Pre-merge schema checks.*Data changed/ }))
      .toBeVisible();
    await expect.element(component.getByText("1 check passed")).toBeVisible();
    expect(component.getByText(/· Out of date/).query()).toBeNull();
  });

  test("includes the schema check in the passing total and System checks run", async () => {
    givenValidators([generateOtherValidator("CoreDataValidator")]);
    setResult(generateBeforeMergeResultWire());
    const component = await render(<Pipeline />);
    await expect.element(component.getByText("2 checks passed")).toBeVisible();
    await component.getByRole("button", { name: "Actions for System checks" }).click();
    await component.getByRole("menuitem", { name: /^Run all/ }).click();
    await expect
      .poll(() =>
        sentRequests()
          .map((r) => r.checkType)
          .sort()
      )
      .toEqual(["DATA", "REPOSITORY", "SCHEMA"]);
  });

  test.each([
    [null, "Not checked against production"],
    [
      generateBeforeMergeResultWire({ status: "WAITING", data_changed: null }, []),
      "Waiting for a worker to run the pre-merge schema checks for production…",
    ],
    [
      generateBeforeMergeResultWire({ data_changed: true }),
      "Data changed since the last pre-merge schema checks",
    ],
    [
      generateBeforeMergeResultWire({ data_changed: null }),
      "Infrahub could not confirm whether data changed since the last pre-merge schema checks. Check again to refresh the results.",
    ],
    [
      generateBeforeMergeResultWire({ out_of_date: true }),
      "Pre-merge schema checks are out of date",
    ],
    [
      generateBeforeMergeResultWire({ status: "FAILED", error: "Calculation stopped" }, []),
      "Calculation stopped",
    ],
    [
      generateBeforeMergeResultWire({}, [generateWouldFailStepWire()]),
      "The merge into production would fail",
    ],
  ] as const)("shows the source branch result: %s", async (result, title) => {
    givenValidators([]);
    setResult(result);
    const component = await render(<Pipeline />);
    const summary = component.getByRole("region", { name: "Pre-merge schema checks" });
    await expect.element(summary).toMatchTextContent(title);
    await expect
      .element(summary.getByRole("link", { name: "Schema Migrations" }))
      .toHaveAttribute(
        "href",
        expect.stringContaining("/proposed-changes/proposed-change-1/schema-migrations")
      );
    expect(resultApi).toHaveBeenCalledWith(expect.objectContaining({ branchName: "feature" }));
  });
  test("links a blocked merge to the staged schema on the source branch", async () => {
    givenValidators([]);
    setResult(
      generateBeforeMergeResultWire(
        {
          refusals: [
            "Branch 'feature' has a staged schema. Apply or discard the staged schema before you merge the branch.",
          ],
        },
        []
      )
    );
    const component = await render(<Pipeline />);
    const summary = component.getByRole("region", { name: "Pre-merge schema checks" });
    await expect
      .element(summary.getByRole("link", { name: "staged schema" }))
      .toHaveAttribute("href", "/staged-schema?branch=feature");
    await expect.element(summary).toMatchTextContent("Merge into production is blocked");
    await expect.element(summary).not.toMatchTextContent(/SchemaChangeStaged/);
  });

  test("blocks running checks when the source branch has a failed merge", async () => {
    givenValidators([]);
    setResult(generateBeforeMergeResultWire());
    const component = await render(<Pipeline failed />);
    await expect.element(component.getByText("The merge into production would pass")).toBeVisible();
    await expect
      .element(component.getByRole("button", { name: "Run all checks again" }))
      .toBeDisabled();
    expect(sentRequests()).toHaveLength(0);
  });

  test.each(["WAITING", "RUNNING"] as const)(
    "follows a %s calculation that the pipeline reuses until the same ID finishes",
    async (status) => {
      givenValidators([]);
      const waiting = status === "WAITING";
      setResult(
        generateBeforeMergeResultWire(
          { status, stage: waiting ? null : "Checking constraints", data_changed: null },
          []
        )
      );
      const component = await render(<Pipeline />);
      await expect
        .element(
          component.getByText(
            waiting
              ? "Waiting for a worker to run the pre-merge schema checks for production…"
              : "Checking constraints"
          )
        )
        .toBeVisible();
      await component.getByRole("button", { name: "Run all checks again" }).click();
      await vi.waitFor(() => expect(sentRequests()).toHaveLength(1));
      setResult(generateBeforeMergeResultWire());
      await expect
        .element(component.getByText("The merge into production would pass"))
        .toBeVisible();
    }
  );

  test("follows a replacement when the existing calculation finishes before Run all reaches it", async ({
    onTestFinished,
  }) => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
    onTestFinished(() => {
      vi.useRealTimers();
    });
    givenValidators([]);
    setResult(
      generateBeforeMergeResultWire({ status: "RUNNING", stage: "Checking constraints" }, [])
    );
    const component = await render(<Pipeline />);
    await expect.element(component.getByText("Checking constraints")).toBeVisible();
    await component.getByRole("button", { name: "Run all checks again" }).click();
    await vi.waitFor(() => expect(sentRequests()).toHaveLength(1));
    setResult(generateBeforeMergeResultWire());
    await vi.advanceTimersByTimeAsync(BEFORE_MERGE_RESULT_POLL_INTERVAL_MS);
    await expect.element(component.getByText("The merge into production would pass")).toBeVisible();
    setResult(generateBeforeMergeResultWire({ id: "next" }, [generateWouldFailStepWire()]));
    await vi.advanceTimersByTimeAsync(BEFORE_MERGE_RESULT_POLL_INTERVAL_MS);
    await expect.element(component.getByText(/The merge into production would fail/)).toBeVisible();
  });

  test("tracks a replacement even when the baseline failed and the next read was running", async ({
    onTestFinished,
  }) => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
    onTestFinished(() => {
      vi.useRealTimers();
    });
    givenValidators([]);
    setResult(
      generateBeforeMergeResultWire({ status: "RUNNING", stage: "Checking constraints" }, [])
    );
    const component = await render(<Pipeline />);
    await expect.element(component.getByText("Checking constraints")).toBeVisible();
    resultApi.mockRejectedValueOnce(new Error("Missing baseline"));
    await component.getByRole("button", { name: "Run all checks again" }).click();
    await vi.waitFor(() => expect(sentRequests()).toHaveLength(1));
    await vi.advanceTimersByTimeAsync(BEFORE_MERGE_RESULT_POLL_INTERVAL_MS);
    setResult(generateBeforeMergeResultWire());
    await vi.advanceTimersByTimeAsync(BEFORE_MERGE_RESULT_POLL_INTERVAL_MS);
    await expect.element(component.getByText("The merge into production would pass")).toBeVisible();
    setResult(generateBeforeMergeResultWire({ id: "next" }, [generateWouldFailStepWire()]));
    await vi.advanceTimersByTimeAsync(BEFORE_MERGE_RESULT_POLL_INTERVAL_MS);
    await expect.element(component.getByText(/The merge into production would fail/)).toBeVisible();
  });

  test("checks again after the start window if a slow pipeline can replace a reused result", async ({
    onTestFinished,
  }) => {
    vi.useFakeTimers({ toFake: ["Date", "setInterval", "clearInterval"] });
    onTestFinished(() => {
      vi.useRealTimers();
    });
    givenValidators([]);
    setResult(
      generateBeforeMergeResultWire({ status: "RUNNING", stage: "Checking constraints" }, [])
    );
    const component = await render(<Pipeline />);
    await expect.element(component.getByText("Checking constraints")).toBeVisible();
    await component.getByRole("button", { name: "Run all checks again" }).click();
    await vi.waitFor(() => expect(sentRequests()).toHaveLength(1));

    vi.setSystemTime(Date.now() + RUN_START_WINDOW_MS);
    setResult(generateBeforeMergeResultWire());
    await vi.advanceTimersByTimeAsync(BEFORE_MERGE_RESULT_POLL_INTERVAL_MS);
    await expect
      .element(component.getByText("The pre-merge schema checks did not return a new result"))
      .toBeVisible();
    setResult(generateBeforeMergeResultWire({ id: "next" }, [generateWouldFailStepWire()]));
    await vi.advanceTimersByTimeAsync(CHECKS_POLL_INTERVAL_MS);
    await expect.element(component.getByText(/The merge into production would fail/)).toBeVisible();
  });

  test("keeps waiting through the previous completed result and accepts a replacement between polls", async () => {
    givenValidators([]);
    setResult(generateBeforeMergeResultWire());
    const component = await render(<Pipeline />);
    await expect.element(component.getByText("The merge into production would pass")).toBeVisible();
    await component.getByRole("button", { name: "Run all checks again" }).click();
    await expect.element(component.getByText("Waiting for pre-merge schema checks…")).toBeVisible();
    setResult(generateBeforeMergeResultWire({ id: "next" }, [generateWouldFailStepWire()]));
    await expect.element(component.getByText(/The merge into production would fail/)).toBeVisible();
    expect(sentRequests()).toEqual([{ proposedChangeId: PROPOSED_CHANGE_ID, checkType: "ALL" }]);
  });
  test("waits for a confirmed start after a failed baseline and tracks the run through a transient error", async ({
    onTestFinished,
  }) => {
    vi.useFakeTimers({ toFake: ["Date", "setInterval", "clearInterval"] });
    onTestFinished(() => {
      vi.useRealTimers();
    });
    givenValidators([]);
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    setResult(generateBeforeMergeResultWire({ id: "cached" }));
    const component = await render(
      <QueryClientProvider client={client}>
        <Pipeline />
      </QueryClientProvider>
    );
    await expect.element(component.getByText("The merge into production would pass")).toBeVisible();

    resultApi.mockRejectedValueOnce(new Error("Baseline unavailable"));
    setResult(generateBeforeMergeResultWire({ id: "previous" }, [generateWouldFailStepWire()]));
    await component.getByRole("button", { name: "Run all checks again" }).click();
    await vi.waitFor(() => expect(sentRequests()).toHaveLength(1));
    const queryKey = schemaChangesQueryKeys.beforeMerge({ branchName: "feature" });
    await client.refetchQueries({ queryKey });
    await expect.element(component.getByText("Waiting for pre-merge schema checks…")).toBeVisible();

    setResult(
      generateBeforeMergeResultWire(
        { id: "new", status: "RUNNING", stage: "Checking constraints" },
        []
      )
    );
    await client.refetchQueries({ queryKey });
    await expect.element(component.getByText("Checking constraints")).toBeVisible();
    vi.setSystemTime(Date.now() + RUN_START_WINDOW_MS);
    resultApi.mockRejectedValueOnce(new Error("Transient read failure"));
    await client.refetchQueries({ queryKey });
    await expect
      .element(component.getByText("Could not load pre-merge schema checks"))
      .toBeVisible();

    await component.rerender(
      <QueryClientProvider client={client}>
        <Pipeline showChecks={false} />
      </QueryClientProvider>
    );
    setResult(generateBeforeMergeResultWire({ id: "new" }));
    await vi.advanceTimersByTimeAsync(BEFORE_MERGE_RESULT_POLL_INTERVAL_MS);
    await expect
      .poll(() => client.getQueryData(queryKey))
      .toMatchObject({ id: "new", status: "DONE" });
  });

  test("accepts a completed replacement after a failed baseline and timeout", async () => {
    givenValidators([]);
    const client = new QueryClient();
    const key = requestedRunsKeys.preMerge(PROPOSED_CHANGE_ID);
    setResult(generateBeforeMergeResultWire({ id: "previous" }));
    const component = await render(
      <QueryClientProvider client={client}>
        <Pipeline />
      </QueryClientProvider>
    );
    await expect.element(component.getByText("The merge into production would pass")).toBeVisible();
    client.setQueryData(key, {
      branchName: "feature",
      completed: {},
      wasRunning: false,
      unavailable: true,
      expiresAt: Date.now(),
    });
    await expect
      .element(component.getByText("The pre-merge schema checks did not return a new result"))
      .toBeVisible();

    setResult(generateBeforeMergeResultWire({ id: "manual" }, [generateWouldFailStepWire()]));
    await client.invalidateQueries({
      queryKey: schemaChangesQueryKeys.beforeMerge({ branchName: "feature" }),
    });

    await expect.element(component.getByText(/The merge into production would fail/)).toBeVisible();
  });

  test.each(["before", "after"])(
    "honors a new Git conflict %s a reused calculation finishes",
    async (order) => {
      const repo = generateOtherValidator("CoreRepositoryValidator");
      givenValidators([repo]);
      setResult(generateBeforeMergeResultWire({ status: "WAITING", data_changed: null }, []));
      const client = new QueryClient();
      const component = await render(
        <QueryClientProvider client={client}>
          <Pipeline />
        </QueryClientProvider>
      );
      await expect.element(component.getByText(/Waiting for a worker/)).toBeVisible();
      await component.getByRole("button", { name: "Run all checks again" }).click();
      await expect
        .poll(() => client.getQueryData(requestedRunsKeys.preMerge(PROPOSED_CHANGE_ID)))
        .toMatchObject({ wasRunning: true });
      const queryKey = schemaChangesQueryKeys.beforeMerge({ branchName: "feature" });
      if (order === "after") {
        setResult(generateBeforeMergeResultWire());
        await client.invalidateQueries({ queryKey });
        await expect
          .element(component.getByText("The merge into production would pass"))
          .toBeVisible();
      }

      const conflict = {
        ...repo,
        git_conflicts: { count: 1 },
        completed_at: { value: "2026-12-19T10:00:00Z" },
      };
      givenValidators([conflict]);
      await client.invalidateQueries({
        queryKey: proposedChangeValidatorsKeys.allWithinProposedChange(PROPOSED_CHANGE_ID),
      });
      await expect
        .element(component.getByText("Git conflicts blocked pre-merge schema checks"))
        .toBeVisible();

      setResult(generateBeforeMergeResultWire({ id: "manual" }));
      await client.invalidateQueries({ queryKey });
      await expect
        .element(component.getByText("The merge into production would pass"))
        .toBeVisible();
    }
  );

  test("only a newly completed Git conflict stops the wait on a synchronized branch", async () => {
    const repo = {
      ...generateOtherValidator("CoreRepositoryValidator"),
      git_conflicts: { count: 1 },
    };
    givenValidators([repo]);
    setResult(generateBeforeMergeResultWire());
    const component = await render(<Pipeline />);
    await component.getByRole("button", { name: "Pre-merge schema checks Passes" }).click();
    await expect.element(component.getByText("The merge into production would pass")).toBeVisible();
    await component.getByRole("button", { name: "Run all checks again" }).click();
    await expect.element(component.getByText("Waiting for pre-merge schema checks…")).toBeVisible();
    givenValidators([{ ...repo, completed_at: { value: "2026-12-19T10:00:00Z" } }]);
    await expect
      .element(component.getByText("Git conflicts blocked pre-merge schema checks"))
      .toBeVisible();
  });
});

test("the tasks link follows changes to the working branch before and after the checks start", async () => {
  const initialUrl = window.location.href;
  const path = "/proposed-changes/" + PROPOSED_CHANGE_ID;
  try {
    window.history.replaceState(null, "", path + "/checks?branch=old");
    const pending = deferred<Awaited<ReturnType<typeof runCheckFromApi>>>();
    vi.mocked(runCheckFromApi).mockReturnValueOnce(pending.promise);
    givenValidators([]);
    const component = await renderChecks();
    await component.getByRole("button", { name: "Run all checks again" }).click();
    await expect.poll(sentRequests).toHaveLength(1);
    window.history.replaceState(null, "", path + "/checks?branch=new");
    pending.resolve({ data: { CoreProposedChangeRunCheck: { ok: true } } });
    const link = component.getByRole("link", { name: "View the tasks" });
    await expect.element(link).toHaveAttribute("href", path + "/tasks?branch=new");
    window.history.replaceState(null, "", path + "/checks?branch=last&at=2026-01-01&filter=a");
    await expect.element(link).toHaveAttribute("href", path + "/tasks?branch=last&at=2026-01-01");
    await link.click();
    expect(window.location.pathname + window.location.search).toBe(
      path + "/tasks?branch=last&at=2026-01-01"
    );
  } finally {
    window.history.replaceState(null, "", initialUrl);
  }
});
