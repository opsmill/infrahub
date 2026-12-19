import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { useBranchStatus } from "@/entities/branches/ui/hooks/use-branch-status";
import { useDefaultBranch } from "@/entities/branches/ui/hooks/use-default-branch";
import { getBeforeMergeResultFromApi } from "@/entities/schema-changes/api/get-before-merge-result-from-api";
import { getMergeApplicationFromApi } from "@/entities/schema-changes/api/get-merge-application-from-api";
import { getSchemaChangeFromApi } from "@/entities/schema-changes/api/get-schema-change-from-api";
import { getSchemaChangeOperationCountsFromApi } from "@/entities/schema-changes/api/get-schema-change-operation-counts-from-api";
import { getSchemaChangeOperationsFromApi } from "@/entities/schema-changes/api/get-schema-change-operations-from-api";
import { getSchemaChangesFromApi } from "@/entities/schema-changes/api/get-schema-changes-from-api";
import { getSchemaChangesToMergeFromApi } from "@/entities/schema-changes/api/get-schema-changes-to-merge-from-api";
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
  generateImpactWire,
  generateOperationsApiResult,
  generateOperationWire,
  generateSchemaChangeApiResult,
  generateSchemaChangeOperation,
  generateSummaryWire,
} from "../../../../tests/fake/schema-change";
import { SchemaMigrationsTabContent } from "./schema-migrations-tab-content";

vi.mock("@/entities/authentication/ui/auth-provider");
vi.mock("@/entities/branches/ui/hooks/use-default-branch");
vi.mock("@/entities/branches/ui/hooks/use-branch-status");
vi.mock("@/entities/schema-changes/api/get-schema-changes-from-api");
vi.mock("@/entities/schema-changes/api/get-schema-changes-to-merge-from-api");
vi.mock("@/entities/schema-changes/api/get-schema-change-from-api");
vi.mock("@/entities/schema-changes/api/get-schema-change-operations-from-api");
vi.mock("@/entities/schema-changes/api/get-schema-change-operation-counts-from-api");
vi.mock("@/entities/schema-changes/api/get-before-merge-result-from-api");
vi.mock("@/entities/schema-changes/api/get-merge-application-from-api");
vi.mock("@/entities/schema-changes/api/get-staged-schema-change-from-api");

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
      staged: { edges: staged ? [{ node: STAGED }] : [] },
    },
  });
  vi.mocked(getSchemaChangesToMergeFromApi).mockResolvedValue({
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

function renderBranchTab(branchName: string) {
  return render(<SchemaMigrationsTabContent branchName={branchName} />);
}

describe("the attempts that did not change the schema", () => {
  const initialPath = window.location.pathname;

  beforeEach(() => {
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
    vi.resetAllMocks();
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
          "The merge stopped before it wrote anything, so it keeps the number of failing objects in its error, not the objects."
        )
      )
      .toBeVisible();
    await expect
      .element(band.getByRole("heading", { name: "1 schema change of the merge: 1 not reached" }))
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
    const summary = screen.getByRole("list", { name: "Result of the schema change" });
    await expect
      .element(summary.getByText("Rolled back in the last merge into main"))
      .toBeVisible();
    await expect
      .element(
        summary.getByText("The merge ran this schema change, then undid it: main is unchanged.")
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
      .getByRole("region", { name: /schema changes of the merge/ })
      .getByRole("list");
    await expect.element(steps.getByText("same_version_other_id")).toBeVisible();
    expect(steps.getByRole("button").elements()).toHaveLength(1);
  });

  test("keeps a rolled-back merge accessible when the pre-merge check cannot load", async () => {
    mockBranch({ branchName: "asset-tag-unique" });
    mockMergeAttempt(ROLLED_BACK_IN_FINAL_CHECK);
    vi.mocked(getBeforeMergeResultFromApi).mockRejectedValue(new Error("Check unavailable"));
    const screen = await renderBranchTab("asset-tag-unique");
    await expect.element(screen.getByText(/Could not load the check of the merge/)).toBeVisible();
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
    await expect.element(band.getByText("Merging into main passes")).toBeVisible();
    await expect
      .element(band.getByText("Checked again after the last merge was rolled back."))
      .toBeVisible();
    const summary = screen.getByRole("list", { name: "Result of the schema change" });
    await expect.element(summary.getByText("Passes on main")).toBeVisible();
    const rowTexts = summary
      .getByRole("listitem")
      .elements()
      .map((row) => row.textContent ?? "");
    const lastMergeRow = rowTexts.findIndex((text) => text.includes("Rolled back in the last"));
    const onMainRow = rowTexts.findIndex((text) => text.includes("Passes on main"));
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
    await expect.element(band.getByText("Merging into main passes", { exact: true })).toBeVisible();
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
      .element(band.getByText("The last merge into main was rolled back in a migration of 00002"))
      .toBeVisible();
    const summary = screen.getByRole("list", { name: "Result of the schema change" });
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
          name: "3 schema changes of the merge: 1 rolled back · 1 failed · 1 not reached",
        })
      )
      .toBeVisible();
    await expect
      .element(band.getByRole("heading", { name: "The schema change that failed: 00002" }))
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
    mockMergeAttempt(null);
    window.history.replaceState(null, "", `${initialPath}?schema_change=${STAGED.id}`);

    // WHEN
    const screen = await renderBranchTab("branch-1");

    // THEN
    await expect
      .element(screen.getByText("1 apply attempt that did not change the branch"))
      .toBeVisible();
    await expect.element(screen.getByText("Apply refused")).toBeVisible();
    await expect
      .element(
        screen.getByText("The impact that refused it is the current one and lists its objects.")
      )
      .toBeVisible();
    await expect
      .element(screen.getByRole("link", { name: "View the failing objects" }))
      .toBeVisible();
    await expect
      .element(screen.getByText("A schema is staged. Apply or discard it to merge."))
      .toBeVisible();
  });

  test("does not ask to check the merge while the staged schema is selected, which hides the button", async () => {
    // GIVEN
    mockBranch({ branchName: "asset-tag-unique", staged: generateApplyRefusedWire() });
    mockMergeAttempt(ROLLED_BACK_IN_FINAL_CHECK);

    // WHEN
    const screen = await renderBranchTab("asset-tag-unique");

    // THEN
    const band = screen.getByRole("region", { name: "Merge into main" });
    await expect.element(band.getByText("Not checked against main")).toBeVisible();
    expect(band.getByText(/^Check it to view/).elements()).toHaveLength(0);
    expect(band.getByRole("button", { name: /^Check/ }).elements()).toHaveLength(0);
  });

  test("gives once the refusal of the merge while a schema is staged, in the words of the API", async () => {
    // GIVEN
    const refusal =
      "A schema change is staged on asset-tag-unique. Apply it with SchemaChangeStagedApply or discard it with SchemaChangeStagedDiscard before merging.";
    mockBranch({ branchName: "asset-tag-unique", staged: generateApplyRefusedWire() });
    mockMergeAttempt(ROLLED_BACK_IN_FINAL_CHECK);
    vi.mocked(getBeforeMergeResultFromApi).mockResolvedValue(
      generateBeforeMergeResultApiResult(generateBeforeMergeResultWire({ refusals: [refusal] }))
    );

    // WHEN
    const screen = await renderBranchTab("asset-tag-unique");

    // THEN
    const band = screen.getByRole("region", { name: "Merge into main" });
    await expect.element(band.getByText(refusal)).toBeVisible();
    expect(
      band.getByText("A schema is staged. Apply or discard it to merge.").elements()
    ).toHaveLength(0);
  });

  test("says merging is not available while a schema is staged, then still shows the last merge that failed", async () => {
    // GIVEN
    mockBranch({ branchName: "asset-tag-unique", staged: generateApplyRefusedWire() });
    mockMergeAttempt(ROLLED_BACK_IN_FINAL_CHECK);

    // WHEN
    const screen = await renderBranchTab("asset-tag-unique");

    // THEN
    const band = screen.getByRole("region", { name: "Merge into main" });
    const lockLine = band.getByText("A schema is staged. Apply or discard it to merge.");
    const lastMerge = band.getByText(
      "The last merge into main was rolled back in the final check: 1 validation failed"
    );
    await expect.element(lockLine).toBeVisible();
    await expect.element(lastMerge).toBeVisible();
    const bandText = band.element().textContent ?? "";
    expect(bandText.indexOf("A schema is staged")).toBeLessThan(
      bandText.indexOf("The last merge into main")
    );
  });

  test.each([
    ["is selected", "", 0],
    ["is not selected", "?schema_change=change-2", 1],
  ])(
    "offers to check the merge again only when the staged schema %s",
    async (_, search, buttonCount) => {
      // GIVEN
      mockBranch({ branchName: "branch-1", staged: generateApplyRefusedWire() });
      mockMergeAttempt(null);
      window.history.replaceState(null, "", `${initialPath}${search}`);

      // WHEN
      const screen = await renderBranchTab("branch-1");

      // THEN
      const band = screen.getByRole("region", { name: "Merge into main" });
      await expect
        .element(band.getByText("A schema is staged. Apply or discard it to merge."))
        .toBeVisible();
      await expect
        .element(screen.getByRole("navigation", { name: "Newer and older schema changes" }))
        .toBeVisible();
      expect(band.getByRole("button", { name: /^Check/ }).elements()).toHaveLength(buttonCount);
    }
  );

  test("lists the operations that the last merge left out of each schema change, with the reason", async () => {
    // GIVEN
    mockBranch({ branchName: "asset-tag-unique" });
    mockMergeAttempt(
      generateMergeApplicationWire({ status: "ROLLED_BACK" }, [
        generateMergeStepWire({
          status: "ROLLED_BACK",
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
    await expect.element(band.getByRole("heading", { name: /^Operations left out/ })).toBeVisible();
    await expect
      .element(band.getByRole("listitem").filter({ hasText: /^Add the attribute asset_tag/ }))
      .toHaveTextContent(
        "Add the attribute asset_tag to TestingDevice · Already exists on default branch"
      );
  });

  test("shows a failed apply first, with the migrations it did not apply, then the older refused apply", async () => {
    // GIVEN
    mockBranch({ branchName: "branch-1", staged: generateApplyFailedWire() });
    mockMergeAttempt(null);
    window.history.replaceState(null, "", `${initialPath}?schema_change=${STAGED.id}`);

    // WHEN
    const screen = await renderBranchTab("branch-1");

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
      .element(screen.getByText(/^Its failing objects are no longer stored/))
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
    mockMergeAttempt(null);
    window.history.replaceState(null, "", `${initialPath}?schema_change=${STAGED.id}`);
    const screen = await renderBranchTab("branch-1");

    // WHEN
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
      .element(screen.getByRole("list", { name: "Result of the schema change" }))
      .toBeVisible();
    expect(screen.getByText(/^Last merge/).elements()).toHaveLength(0);
    expect(screen.getByText(/apply attempt/).elements()).toHaveLength(0);
    expect(screen.getByRole("button", { name: "Details", exact: true }).elements()).toHaveLength(0);
  });
});
