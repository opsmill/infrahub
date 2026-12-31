import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { SchemaMigrationsTabContent } from "@/pages/schema-migrations/schema-migrations-tab-content";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { getBranchActionState } from "@/entities/branches/domain/use-cases/get-branch-action-state";
import { CurrentBranchProvider } from "@/entities/branches/ui/current-branch-provider";
import { useBranchStatus } from "@/entities/branches/ui/hooks/use-branch-status";
import { useDefaultBranch } from "@/entities/branches/ui/hooks/use-default-branch";
import { hasGlobalPermission } from "@/entities/permission/domain/use-cases/has-global-permission";
import { getBeforeMergeResultFromApi } from "@/entities/schema-changes/api/get-before-merge-result-from-api";
import { getMergeApplicationFromApi } from "@/entities/schema-changes/api/get-merge-application-from-api";
import { getSchemaChangeFromApi } from "@/entities/schema-changes/api/get-schema-change-from-api";
import { getSchemaChangeOperationCountsFromApi } from "@/entities/schema-changes/api/get-schema-change-operation-counts-from-api";
import { getSchemaChangeOperationsFromApi } from "@/entities/schema-changes/api/get-schema-change-operations-from-api";
import { getSchemaChangesFromApi } from "@/entities/schema-changes/api/get-schema-changes-from-api";
import { getStagedSchemaChangeFromApi } from "@/entities/schema-changes/api/get-staged-schema-change-from-api";

import { render } from "../../../../tests/components/render";
import {
  generateBeforeMergeResultApiResult,
  generateBeforeMergeResultWire,
} from "../../../../tests/fake/before-merge-result";
import { generateBranch } from "../../../../tests/fake/branch";
import {
  generateMergeApplicationApiResult,
  generateMergeApplicationWire,
  generateMergeStepWire,
  REFUSED_BEFORE_FIRST_WRITE,
  ROLLED_BACK_IN_FINAL_CHECK,
  ROLLED_BACK_IN_MIGRATION,
} from "../../../../tests/fake/merge-application";
import {
  generateApplyFailedWire,
  generateApplyRefusedWire,
  generateDetailWire,
  generateImpactStepWire,
  generateImpactWire,
  generateOperationsApiResult,
  generateOperationWire,
  generateSchemaChangeApiResult,
  generateSchemaChangeOperation,
  generateSummaryWire,
  generateValidationWire,
} from "../../../../tests/fake/schema-change";
import { StagedSchemaPage } from "./staged-schema-page";

vi.mock("@/entities/permission/domain/use-cases/has-global-permission");
vi.mock("@/entities/branches/domain/use-cases/get-branch-action-state");
vi.mock("@/entities/authentication/ui/auth-provider");
vi.mock("@/entities/branches/ui/hooks/use-default-branch");
vi.mock("@/entities/branches/ui/hooks/use-branch-status");
vi.mock("@/entities/schema-changes/api/get-schema-changes-from-api");
vi.mock("@/entities/schema-changes/api/get-schema-change-from-api");
vi.mock("@/entities/schema-changes/api/get-schema-change-operations-from-api");
vi.mock("@/entities/schema-changes/api/get-schema-change-operation-counts-from-api");
vi.mock("@/entities/schema-changes/api/get-before-merge-result-from-api");
vi.mock("@/entities/schema-changes/api/get-merge-application-from-api");
vi.mock("@/entities/schema-changes/api/get-staged-schema-change-from-api");

const STAGED_REFUSAL =
  "Branch 'asset-tag-unique' has a staged schema. Apply or discard the staged schema before you merge the branch.";
const NEWEST = generateSummaryWire({ id: "change-2", name: "00002_change", version: 2 });
const OLDEST = generateSummaryWire({ id: "change-1", name: "00001_change", version: 1 });
const STAGED = generateSummaryWire({
  id: "staged-1",
  name: "slot_number_add",
  status: "STAGED",
  version: null,
  applied_at: null,
});

type DetailWire = ReturnType<typeof generateDetailWire>;

function mockBranch({
  branchName,
  staged = null,
}: {
  branchName: string;
  staged?: DetailWire | null;
}) {
  const summaries = [NEWEST, OLDEST];
  vi.mocked(getSchemaChangesFromApi).mockResolvedValue({
    data: {
      InfrahubSchemaChange: { count: summaries.length, edges: summaries.map((node) => ({ node })) },
    },
  });
  vi.mocked(getSchemaChangeFromApi).mockImplementation(async ({ schemaChangeId }) => {
    if (schemaChangeId === STAGED.id && staged) {
      return generateSchemaChangeApiResult({ ...staged, ...STAGED, branch: branchName });
    }
    const summary = summaries.find(({ id }) => id === schemaChangeId);
    return generateSchemaChangeApiResult(
      summary ? generateDetailWire({ ...summary, branch: branchName }) : null
    );
  });
  vi.mocked(getSchemaChangeOperationsFromApi).mockImplementation(async ({ schemaChangeId }) =>
    generateOperationsApiResult(schemaChangeId, [generateOperationWire({ position: 0 })])
  );
  vi.mocked(getSchemaChangeOperationCountsFromApi).mockResolvedValue({
    data: { InfrahubSchemaChange: { edges: [] } },
  });
  vi.mocked(getStagedSchemaChangeFromApi).mockResolvedValue({
    data: {
      InfrahubSchemaChange: {
        edges: staged
          ? [
              {
                node: {
                  id: STAGED.id,
                  name: STAGED.name,
                  impact: null,
                  steps: { count: 0, edges: [] },
                },
              },
            ]
          : [],
      },
    },
  });
}

function mockMergeAttempt(wire: Parameters<typeof generateMergeApplicationApiResult>[0]) {
  vi.mocked(getMergeApplicationFromApi).mockResolvedValue(generateMergeApplicationApiResult(wire));
}

function renderStagedPage() {
  return render(
    <CurrentBranchProvider
      value={{ currentBranch: generateBranch({ name: "branch-1" }), setCurrentBranch: () => {} }}
    >
      <StagedSchemaPage />
    </CurrentBranchProvider>
  );
}

function renderBranchTab(branchName: string) {
  return render(<SchemaMigrationsTabContent branchName={branchName} />);
}

describe("the attempts that did not change the schema", () => {
  const initialPath = window.location.pathname;

  beforeEach(() => {
    vi.resetAllMocks();
    vi.mocked(hasGlobalPermission).mockResolvedValue(true);
    vi.mocked(getBranchActionState).mockResolvedValue({ ongoingTaskCount: 0 });
    vi.mocked(useAuth).mockReturnValue({
      accessToken: "token",
      isAuthenticated: true,
      setToken: () => {},
      user: { id: "user-1" },
    });
    vi.mocked(useDefaultBranch).mockReturnValue(generateBranch({ name: "main", is_default: true }));
    vi.mocked(useBranchStatus).mockReturnValue("OPEN");
    vi.mocked(getBeforeMergeResultFromApi).mockResolvedValue(
      generateBeforeMergeResultApiResult(null)
    );
  });

  afterEach(() => {
    window.history.replaceState(null, "", initialPath);
  });

  test("says that the last merge was refused before its first write", async () => {
    // GIVEN
    mockBranch({ branchName: "serial-required" });
    mockMergeAttempt(REFUSED_BEFORE_FIRST_WRITE);

    // WHEN
    const screen = await renderBranchTab("serial-required");

    // THEN
    const band = screen.getByRole("region", { name: "Merge into main" });
    await expect
      .element(band.getByText("The last merge into main was refused before the first write"))
      .toBeVisible();
    await expect.element(band.getByText(/^Ended/)).toBeVisible();
  });

  test("details a merge refused before its first write, which stores no failing objects", async () => {
    // GIVEN
    mockBranch({ branchName: "serial-required" });
    mockMergeAttempt(REFUSED_BEFORE_FIRST_WRITE);
    const screen = await renderBranchTab("serial-required");
    const band = screen.getByRole("region", { name: "Merge into main" });

    // WHEN
    await band.getByRole("button", { name: "Details", exact: true }).click();

    // THEN
    await expect
      .element(band.getByRole("button", { name: "Hide details" }))
      .toHaveAttribute("aria-expanded", "true");
    await expect.element(band.getByText(/failed for 1 object/)).toBeVisible();
    await expect
      .element(
        band.getByText(
          "The merge was refused before it changed main. For failed validations, the error shows how many objects failed without listing them."
        )
      )
      .toBeVisible();
    await expect
      .element(band.getByRole("heading", { name: "1 schema revision in the merge: 1 not reached" }))
      .toBeVisible();
  });

  test("says that the last merge was rolled back in the final check, and what it did with each revision", async () => {
    // GIVEN
    mockBranch({ branchName: "asset-tag-unique" });
    mockMergeAttempt(ROLLED_BACK_IN_FINAL_CHECK);

    // WHEN
    const screen = await renderBranchTab("asset-tag-unique");

    // THEN
    const band = screen.getByRole("region", { name: "Merge into main" });
    await expect
      .element(
        band.getByText(
          "The last merge into main was rolled back in the final check: 1 validation failed"
        )
      )
      .toBeVisible();
    const summary = screen.getByRole("list", { name: "Result of the schema revision" });
    await expect
      .element(summary.getByText("Rolled back in the last merge into main"))
      .toBeVisible();
    await expect
      .element(
        summary.getByText(
          "The merge applied this schema revision, then rolled it back. main is unchanged."
        )
      )
      .toBeVisible();
  });

  test("opens from the last merge only the schema changes that its steps name by ID", async () => {
    // GIVEN
    mockBranch({ branchName: "asset-tag-unique" });
    mockMergeAttempt(
      generateMergeApplicationWire({ status: "ROLLED_BACK" }, [
        generateMergeStepWire({ status: "ROLLED_BACK", summary: "listed_by_id" }),
        generateMergeStepWire({
          id: "merge-step-2",
          status: "ROLLED_BACK",
          summary: "same_version_other_id",
          schema_change: { id: "change-deleted", branch: "asset-tag-unique", version: 2 },
        }),
      ])
    );
    const screen = await renderBranchTab("asset-tag-unique");
    const band = screen.getByRole("region", { name: "Merge into main" });

    // WHEN
    await band.getByRole("button", { name: "Details", exact: true }).click();

    // THEN
    const steps = band
      .getByRole("region", { name: /schema revisions in the merge/ })
      .getByRole("list");
    await expect.element(steps.getByText("same_version_other_id")).toBeVisible();
    expect(steps.getByRole("button").elements()).toHaveLength(1);
  });

  test("keeps a rolled-back merge accessible when the pre-merge check cannot load", async () => {
    mockBranch({ branchName: "asset-tag-unique", staged: generateApplyRefusedWire() });
    mockMergeAttempt(ROLLED_BACK_IN_FINAL_CHECK);
    vi.mocked(getBeforeMergeResultFromApi).mockRejectedValue(new Error("Check unavailable"));
    const screen = await renderBranchTab("asset-tag-unique");
    await expect.element(screen.getByText(/Could not load pre-merge schema checks/)).toBeVisible();
    await expect.element(screen.getByRole("link", { name: "staged schema" })).toBeVisible();
    await screen.getByRole("button", { name: "Details", exact: true }).click();
    await expect
      .element(
        screen.getByRole("heading", { name: "Final check of the merge: 1 failed validation" })
      )
      .toBeVisible();
  });

  test("lists the objects that failed the final check of a rolled back merge", async () => {
    // GIVEN
    mockBranch({ branchName: "asset-tag-unique" });
    mockMergeAttempt(ROLLED_BACK_IN_FINAL_CHECK);
    const screen = await renderBranchTab("asset-tag-unique");
    const band = screen.getByRole("region", { name: "Merge into main" });

    // WHEN
    await band.getByRole("button", { name: "Details", exact: true }).click();

    // THEN
    await expect
      .element(band.getByRole("heading", { name: "Final check of the merge: 1 failed validation" }))
      .toBeVisible();
    await expect.element(band.getByText("asset_tag.value='unassigned'").first()).toBeVisible();
    await expect.element(band.getByText("3 failing objects")).toBeVisible();
    const failingObjects = band.getByRole("list", { name: /^Failing objects of / });
    await expect.element(failingObjects).toBeVisible();
    expect(failingObjects.getByRole("listitem").elements()).toHaveLength(3);
    await expect.element(failingObjects.getByText("device-1", { exact: true })).toBeVisible();
    expect(failingObjects.getByRole("link").elements()).toHaveLength(0);
  });

  test("says that a check after a rolled back merge passes again, and leads each card with the last merge", async () => {
    // GIVEN
    mockBranch({ branchName: "asset-tag-unique" });
    mockMergeAttempt(ROLLED_BACK_IN_FINAL_CHECK);
    vi.mocked(getBeforeMergeResultFromApi).mockResolvedValue(
      generateBeforeMergeResultApiResult(
        generateBeforeMergeResultWire({ calculated_at: "2026-12-15T13:00:00Z" })
      )
    );

    // WHEN
    const screen = await renderBranchTab("asset-tag-unique");

    // THEN
    const band = screen.getByRole("region", { name: "Merge into main" });
    await expect.element(band.getByText("The merge into main would pass")).toBeVisible();
    await expect
      .element(band.getByText("Checked again after the last merge was rolled back."))
      .toBeVisible();
    const summary = screen.getByRole("list", { name: "Result of the schema revision" });
    await expect.element(summary.getByText("Schema revision passes on main")).toBeVisible();
    const rowTexts = summary
      .getByRole("listitem")
      .elements()
      .map((row) => row.textContent ?? "");
    const lastMergeRow = rowTexts.findIndex((text) => text.includes("Rolled back in the last"));
    const onMainRow = rowTexts.findIndex((text) => text.includes("Schema revision passes on main"));
    expect(lastMergeRow).toBeGreaterThanOrEqual(0);
    expect(lastMergeRow).toBeLessThan(onMainRow);
  });

  test("does not say that the check ran again when it is older than the last merge", async () => {
    // GIVEN
    mockBranch({ branchName: "asset-tag-unique" });
    mockMergeAttempt(ROLLED_BACK_IN_FINAL_CHECK);
    vi.mocked(getBeforeMergeResultFromApi).mockResolvedValue(
      generateBeforeMergeResultApiResult(generateBeforeMergeResultWire())
    );

    // WHEN
    const screen = await renderBranchTab("asset-tag-unique");

    // THEN
    const band = screen.getByRole("region", { name: "Merge into main" });
    await expect
      .element(band.getByText("The merge into main would pass", { exact: true }))
      .toBeVisible();
  });

  test("names the schema change that failed in a rolled back merge, with its error", async () => {
    // GIVEN
    mockBranch({ branchName: "add-location" });
    mockMergeAttempt(ROLLED_BACK_IN_MIGRATION);

    // WHEN
    const screen = await renderBranchTab("add-location");

    // THEN
    const band = screen.getByRole("region", { name: "Merge into main" });
    await expect
      .element(
        band.getByText(
          "The last merge into main was rolled back in a migration of schema revision 00002"
        )
      )
      .toBeVisible();
    const summary = screen.getByRole("list", { name: "Result of the schema revision" });
    await expect.element(summary.getByText("Failed in the last merge into main")).toBeVisible();
    await expect
      .element(summary.getByText("The location of the devices could not be added"))
      .toBeVisible();
  });

  test("details the migration that failed in a rolled back merge, with its error once", async () => {
    // GIVEN
    mockBranch({ branchName: "add-location" });
    mockMergeAttempt(ROLLED_BACK_IN_MIGRATION);
    const screen = await renderBranchTab("add-location");
    const band = screen.getByRole("region", { name: "Merge into main" });

    // WHEN
    await band.getByRole("button", { name: "Details", exact: true }).click();

    // THEN
    await expect
      .element(
        band.getByRole("heading", {
          name: "3 schema revisions in the merge: 1 rolled back · 1 failed · 1 not reached",
        })
      )
      .toBeVisible();
    await expect
      .element(band.getByRole("heading", { name: "The schema revision that failed: 00002" }))
      .toBeVisible();
    await expect
      .element(band.getByText("The location of the devices could not be added"))
      .toBeVisible();
    // The step repeats the error of the merge, so the error shows once, under the schema change that failed.
    expect(band.getByText(/^Failed to merge branch 'add-location'/).elements()).toHaveLength(1);
  });

  test("shows a refused apply in the staged card, with its failing objects in the current impact", async () => {
    // GIVEN
    mockBranch({ branchName: "branch-1", staged: generateApplyRefusedWire() });
    const screen = await renderStagedPage();

    // THEN
    await expect
      .element(screen.getByText("1 apply attempt that did not change the branch"))
      .toBeVisible();
    await expect.element(screen.getByText("Apply refused")).toBeVisible();
    await expect.element(screen.getByRole("link", { name: "View the refused run" })).toBeVisible();
    await expect
      .element(screen.getByText("The current impact lists the objects that failed."))
      .toBeVisible();
    await expect
      .element(screen.getByRole("link", { name: "View the failing objects" }))
      .toBeVisible();
    expect(screen.getByRole("region", { name: "Merge into main" }).elements()).toHaveLength(0);
  });

  test("links to validation results when the current impact hides all failing objects", async () => {
    // GIVEN
    const validation = generateValidationWire({
      result: "FAILED",
      failing_nodes: { count: 0, hidden_count: 3, total: 3, edges: [] },
    });
    const step = generateImpactStepWire({
      status: "WOULD_FAIL",
      validations: { count: 1, edges: [{ node: validation }] },
    });
    mockBranch({
      branchName: "branch-1",
      staged: {
        ...generateApplyRefusedWire(),
        impact: generateImpactWire({ steps: { count: 1, edges: [{ node: step }] } }),
      },
    });

    // WHEN
    const screen = await renderStagedPage();

    // THEN
    await expect
      .element(screen.getByRole("link", { name: "View validation results" }))
      .toBeVisible();
    expect(
      screen.getByText("The current impact lists the objects that failed.").query()
    ).toBeNull();
  });

  test("links to the staged schema once and preserves unrelated merge blockers", async () => {
    // GIVEN
    mockBranch({ branchName: "asset-tag-unique", staged: generateApplyRefusedWire() });
    mockMergeAttempt(ROLLED_BACK_IN_FINAL_CHECK);
    vi.mocked(getBeforeMergeResultFromApi).mockResolvedValue(
      generateBeforeMergeResultApiResult(
        generateBeforeMergeResultWire({ refusals: [STAGED_REFUSAL, "Another merge is running."] })
      )
    );

    // WHEN
    const screen = await renderBranchTab("asset-tag-unique");

    // THEN
    const band = screen.getByRole("region", { name: "Merge into main" });
    await expect.element(band.getByText("Another merge is running.")).toBeVisible();
    const link = band.getByRole("link", { name: "staged schema" });
    await expect.element(link).toHaveAttribute("href", "/staged-schema?branch=asset-tag-unique");
    expect(link.elements()).toHaveLength(1);
    await expect.element(band).not.toMatchTextContent(/SchemaChangeStaged/);
  });

  test("does not ask users to resolve a staged change that is already gone", async () => {
    mockBranch({ branchName: "asset-tag-unique" });
    mockMergeAttempt(null);
    vi.mocked(getBeforeMergeResultFromApi).mockResolvedValue(
      generateBeforeMergeResultApiResult(
        generateBeforeMergeResultWire({
          refusals: [
            "A schema change is staged on branch 'asset-tag-unique'. Apply it with SchemaChangeStagedApply or discard it with SchemaChangeStagedDiscard before you merge the branch.",
          ],
          out_of_date: true,
        })
      )
    );
    const screen = await renderBranchTab("asset-tag-unique");
    const band = screen.getByRole("region", { name: "Merge into main" });
    await expect
      .element(band)
      .toMatchTextContent(
        "A schema was staged on asset-tag-unique when the pre-merge schema checks ran."
      );
    await expect.element(band).not.toMatchTextContent(/Apply or discard|SchemaChangeStaged/);
  });

  test("says merging is not available while a schema is staged, then still shows the last merge that failed", async () => {
    // GIVEN
    mockBranch({ branchName: "asset-tag-unique", staged: generateApplyRefusedWire() });
    mockMergeAttempt(ROLLED_BACK_IN_FINAL_CHECK);

    // WHEN
    const screen = await renderBranchTab("asset-tag-unique");

    // THEN
    const band = screen.getByRole("region", { name: "Merge into main" });
    const lockLine = band.getByRole("link", { name: "staged schema" });
    const lastMerge = band.getByText(
      "The last merge into main was rolled back in the final check: 1 validation failed"
    );
    await expect.element(lockLine).toBeVisible();
    await expect.element(band).toMatchTextContent("Merge into main is blocked");
    await expect.element(lastMerge).toBeVisible();
    const bandText = band.element().textContent ?? "";
    expect(bandText.indexOf("Apply or discard the staged schema")).toBeLessThan(
      bandText.indexOf("The last merge into main")
    );
  });

  test("keeps the merge check available in history when the branch has a staged schema", async () => {
    mockBranch({ branchName: "branch-1", staged: generateApplyRefusedWire() });
    mockMergeAttempt(null);
    vi.mocked(getBeforeMergeResultFromApi).mockResolvedValue(
      generateBeforeMergeResultApiResult(generateBeforeMergeResultWire())
    );

    const screen = await renderBranchTab("branch-1");
    const band = screen.getByRole("region", { name: "Merge into main" });
    await expect.element(band.getByRole("link", { name: "staged schema" })).toBeVisible();
    await expect.element(band.getByRole("button", { name: /^Check/ })).toBeVisible();
    await expect.element(band).toMatchTextContent("Merge into main is blocked");
  });

  test("lists the operations that the last merge left out of each schema change, with the reason", async () => {
    // GIVEN
    mockBranch({ branchName: "asset-tag-unique" });
    mockMergeAttempt(
      generateMergeApplicationWire({ status: "ROLLED_BACK" }, [
        generateMergeStepWire({
          status: "SKIPPED",
          left_out_operations: [
            {
              reason: "ALREADY_EXISTS_ON_DEFAULT_BRANCH",
              operation: generateSchemaChangeOperation({
                operation_type: "ELEMENT_ADD",
                kind: "TestingDevice",
                element_name: "asset_tag",
                property_name: null,
              }),
            },
          ],
        }),
      ])
    );
    const screen = await renderBranchTab("asset-tag-unique");
    const band = screen.getByRole("region", { name: "Merge into main" });

    // WHEN
    await band.getByRole("button", { name: "Details", exact: true }).click();

    // THEN
    await expect
      .element(band.getByRole("heading", { name: /1 schema revision in the merge: 1 left out/ }))
      .toBeVisible();
    await expect.element(band.getByRole("heading", { name: /^Operations left out/ })).toBeVisible();
    await expect
      .element(band.getByRole("listitem").filter({ hasText: /^Add the attribute asset_tag/ }))
      .toHaveTextContent(
        "Add the attribute asset_tag to TestingDevice · This element already exists on main."
      );
  });

  test("shows a failed apply first, with the migrations it did not apply, then the older refused apply", async () => {
    // GIVEN
    mockBranch({ branchName: "branch-1", staged: generateApplyFailedWire() });
    const screen = await renderStagedPage();

    // THEN
    await expect
      .element(screen.getByText("2 apply attempts that did not change the branch"))
      .toBeVisible();
    await expect.element(screen.getByText("Apply failed").first()).toBeVisible();
    await expect.element(screen.getByText("2 migrations: 1 failed, 1 rolled back")).toBeVisible();
    // The failed migration shows the error that the apply repeats, so it shows once.
    const summary = screen.getByRole("list", { name: "Result of the schema change" });
    expect(
      summary.getByText(/^Pool LocationRack.slot_number has no free number left/).elements()
    ).toHaveLength(1);
    await expect
      .element(screen.getByText(/^The failing objects for this run are no longer available/))
      .toBeVisible();
    await expect
      .element(screen.getByRole("link", { name: "View the current impact" }))
      .toBeVisible();
  });

  test("leads to the impact row while the impact is calculated again after a refused apply", async () => {
    // GIVEN
    mockBranch({
      branchName: "branch-1",
      staged: {
        ...generateApplyRefusedWire(),
        impact: generateImpactWire({ status: "RUNNING", calculated_at: "2026-12-15T14:30:00Z" }),
      },
    });
    const screen = await renderStagedPage();

    // WHEN
    await expect
      .element(
        screen.getByText("The failing objects for this run are no longer available.", {
          exact: true,
        })
      )
      .toBeVisible();
    await screen.getByRole("link", { name: "View the current impact" }).click();

    // THEN
    await expect
      .poll(() => document.activeElement?.textContent)
      .toMatch(/^Calculating the impact on branch-1/);
  });

  test("links a schema change of the default branch that the last merge ran to the history of the default branch", async () => {
    // GIVEN
    mockBranch({ branchName: "asset-tag-unique" });
    mockMergeAttempt(
      generateMergeApplicationWire({ status: "ROLLED_BACK" }, [
        generateMergeStepWire({
          id: "merge-step-main",
          direction: "DEFAULT_ON_BRANCH",
          status: "APPLIED",
          summary: "locationsite_city_update",
          schema_change: { id: "main-change-7", branch: "main", version: 7 },
        }),
      ])
    );
    const screen = await renderBranchTab("asset-tag-unique");
    const band = screen.getByRole("region", { name: "Merge into main" });

    // WHEN
    await band.getByRole("button", { name: "Details", exact: true }).click();

    // THEN
    const link = band.getByRole("link", { name: "locationsite_city_update · main" });
    await expect.element(link).toBeVisible();
    expect(link.element().getAttribute("href")).toBe(
      "/schema-migrations?schema_change=main-change-7"
    );
  });

  test("says that the last merge could not be loaded, in the band and in the card", async () => {
    // GIVEN
    mockBranch({ branchName: "asset-tag-unique" });
    vi.mocked(getMergeApplicationFromApi).mockRejectedValue(new Error("The server is unavailable"));

    // WHEN
    const screen = await renderBranchTab("asset-tag-unique");

    // THEN
    const band = screen.getByRole("region", { name: "Merge into main" });
    const message = "Could not load the last merge into main: The server is unavailable";
    await expect.element(band.getByText(message)).toBeVisible();
    await expect.element(screen.getByText(message).nth(1)).toBeVisible();
  });

  test("reads the last merge again when the user tries again after it could not be loaded", async () => {
    // GIVEN
    mockBranch({ branchName: "asset-tag-unique" });
    vi.mocked(getMergeApplicationFromApi).mockRejectedValue(new Error("The server is unavailable"));
    const screen = await renderBranchTab("asset-tag-unique");
    const band = screen.getByRole("region", { name: "Merge into main" });
    const message = "Could not load the last merge into main: The server is unavailable";
    await expect.element(screen.getByText(message).nth(1)).toBeVisible();
    mockMergeAttempt(null);

    // WHEN
    await band.getByRole("button", { name: "Try again" }).click();

    // THEN
    await expect.element(band.getByText(message)).not.toBeInTheDocument();
  });

  test("shows no attempt when the branch never tried to merge and its staged schema was never applied", async () => {
    // GIVEN
    mockBranch({ branchName: "asset-tag-unique" });
    mockMergeAttempt(null);

    // WHEN
    const screen = await renderBranchTab("asset-tag-unique");

    // THEN
    await expect
      .element(screen.getByRole("list", { name: "Result of the schema revision" }))
      .toBeVisible();
    expect(screen.getByText(/^Last merge/).elements()).toHaveLength(0);
    expect(screen.getByText(/apply attempt/).elements()).toHaveLength(0);
    expect(screen.getByRole("button", { name: "Details", exact: true }).elements()).toHaveLength(0);
  });
});
