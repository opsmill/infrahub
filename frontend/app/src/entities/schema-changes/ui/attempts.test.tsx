import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { useDefaultBranch } from "@/entities/branches/ui/hooks/use-default-branch";
import { useIsBranchMerged } from "@/entities/branches/ui/hooks/use-is-branch-merged";
import { getBeforeMergeResultFromApi } from "@/entities/schema-changes/api/get-before-merge-result-from-api";
import { getMergeApplicationFromApi } from "@/entities/schema-changes/api/get-merge-application-from-api";
import { getSchemaChangeFromApi } from "@/entities/schema-changes/api/get-schema-change-from-api";
import { getSchemaChangeOperationCountsFromApi } from "@/entities/schema-changes/api/get-schema-change-operation-counts-from-api";
import { getSchemaChangeOperationsFromApi } from "@/entities/schema-changes/api/get-schema-change-operations-from-api";
import { getSchemaChangesFromApi } from "@/entities/schema-changes/api/get-schema-changes-from-api";
import { getStagedSchemaChangeFromApi } from "@/entities/schema-changes/api/get-staged-schema-change-from-api";

import { render } from "../../../../tests/components/render";
import { generateBeforeMergeResultApiResult } from "../../../../tests/fake/before-merge-result";
import { generateBranch } from "../../../../tests/fake/branch";
import {
  generateMergeApplicationApiResult,
  REFUSED_BEFORE_FIRST_WRITE,
  ROLLED_BACK_IN_FINAL_CHECK,
  ROLLED_BACK_IN_MIGRATION,
} from "../../../../tests/fake/merge-application";
import {
  generateApplyFailedWire,
  generateApplyRefusedWire,
  generateDetailWire,
  generateOperationsApiResult,
  generateOperationWire,
  generateSchemaChangeApiResult,
  generateSummaryWire,
} from "../../../../tests/fake/schema-change";
import { SchemaMigrationsTabContent } from "./schema-migrations-tab-content";

vi.mock("@/entities/authentication/ui/auth-provider");
vi.mock("@/entities/branches/ui/hooks/use-default-branch");
vi.mock("@/entities/branches/ui/hooks/use-is-branch-merged");
vi.mock("@/entities/schema-changes/api/get-schema-changes-from-api");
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
                  impact: null,
                  steps: { edges: [] },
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
  return render(
    <SchemaMigrationsTabContent
      branchName={branchName}
      schemaDiffUrl={`/branches/${branchName}/schema`}
    />
  );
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
    vi.mocked(useIsBranchMerged).mockReturnValue(false);
    vi.mocked(getBeforeMergeResultFromApi).mockResolvedValue(
      generateBeforeMergeResultApiResult(null)
    );
  });

  afterEach(() => {
    vi.resetAllMocks();
    window.history.replaceState(null, "", initialPath);
  });

  test("says that the last merge was refused before its first write, which stores no failing objects", async () => {
    mockBranch({ branchName: "serial-required" });
    mockMergeAttempt(REFUSED_BEFORE_FIRST_WRITE);
    const screen = await renderBranchTab("serial-required");

    const band = screen.getByRole("region", { name: "Merge into main" });
    await expect.element(band.getByText(/^Last merge refused on/)).toBeVisible();
    await expect.element(band.getByText(/, before the first write$/)).toBeVisible();

    await band.getByRole("button", { name: "View the merge attempt" }).click();
    const dialog = screen.getByRole("dialog", { name: "The last merge into main" });
    await expect.element(dialog.getByText(/failed for 1 object/)).toBeVisible();
    await expect
      .element(
        dialog.getByText(
          "Infrahub does not store the failing objects of a merge refused before its first write."
        )
      )
      .toBeVisible();
    await expect
      .element(dialog.getByRole("heading", { name: "1 step: 1 not reached" }))
      .toBeVisible();
  });

  test("lists the objects that failed the final check of a rolled back merge, and marks each revision it ran", async () => {
    mockBranch({ branchName: "asset-tag-unique" });
    mockMergeAttempt(ROLLED_BACK_IN_FINAL_CHECK);
    const screen = await renderBranchTab("asset-tag-unique");

    const band = screen.getByRole("region", { name: "Merge into main" });
    await expect
      .element(
        band.getByText(/^Last merge rolled back on .*, in the final check: 3 objects failed$/)
      )
      .toBeVisible();
    const summary = screen.getByRole("list", { name: "Result of the schema change" });
    await expect.element(summary.getByText("Last merge:")).toBeVisible();
    await expect.element(summary.getByText("Rolled back", { exact: true })).toBeVisible();

    await band.getByRole("button", { name: "View the merge attempt" }).click();
    const dialog = screen.getByRole("dialog", { name: "The last merge into main" });
    await expect
      .element(dialog.getByRole("heading", { name: "Final check: 2 validations" }))
      .toBeVisible();
    await expect.element(dialog.getByText("asset_tag.value='unassigned'").first()).toBeVisible();
    await expect.element(dialog.getByText("3 failing objects")).toBeVisible();
  });

  test("names the migration that failed in a rolled back merge, with its error", async () => {
    mockBranch({ branchName: "add-location" });
    mockMergeAttempt(ROLLED_BACK_IN_MIGRATION);
    const screen = await renderBranchTab("add-location");

    const band = screen.getByRole("region", { name: "Merge into main" });
    await expect
      .element(band.getByText(/^Last merge rolled back on .*, in a migration of 00002$/))
      .toBeVisible();
    const summary = screen.getByRole("list", { name: "Result of the schema change" });
    await expect.element(summary.getByText("Failed", { exact: true })).toBeVisible();

    await band.getByRole("button", { name: "View the merge attempt" }).click();
    const dialog = screen.getByRole("dialog", { name: "The last merge into main" });
    await expect
      .element(
        dialog.getByRole("heading", { name: "3 steps: 1 rolled back · 1 failed · 1 not reached" })
      )
      .toBeVisible();
    await expect
      .element(dialog.getByRole("heading", { name: "The step that failed: 00002" }))
      .toBeVisible();
    await expect
      .element(dialog.getByText("The location of the devices could not be added"))
      .toBeVisible();
    // The step repeats the error of the merge, so the error shows once, under the step that failed.
    expect(dialog.getByText(/^Failed to merge branch 'add-location'/).elements()).toHaveLength(1);
  });

  test("shows a refused apply in the staged card, with its failing objects in the current impact", async () => {
    mockBranch({ branchName: "branch-1", staged: generateApplyRefusedWire() });
    mockMergeAttempt(null);
    window.history.replaceState(null, "", `${initialPath}?schema_change=${STAGED.id}`);
    const screen = await renderBranchTab("branch-1");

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
      .element(screen.getByText(/^Merging is not available while a schema is staged/))
      .toBeVisible();
  });

  test("shows a failed apply first, with the migrations it did not apply, then the older refused apply", async () => {
    mockBranch({ branchName: "branch-1", staged: generateApplyFailedWire() });
    mockMergeAttempt(null);
    window.history.replaceState(null, "", `${initialPath}?schema_change=${STAGED.id}`);
    const screen = await renderBranchTab("branch-1");

    await expect
      .element(screen.getByText("2 apply attempts that did not change the branch"))
      .toBeVisible();
    await expect.element(screen.getByText("Apply failed")).toBeVisible();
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

  test("shows no attempt when the branch never tried to merge and its staged schema was never applied", async () => {
    mockBranch({ branchName: "asset-tag-unique" });
    mockMergeAttempt(null);
    const screen = await renderBranchTab("asset-tag-unique");

    await expect
      .element(screen.getByRole("list", { name: "Result of the schema change" }))
      .toBeVisible();
    expect(screen.getByText(/^Last merge/).elements()).toHaveLength(0);
    expect(screen.getByText(/apply attempt/).elements()).toHaveLength(0);
    expect(screen.getByRole("button", { name: "View the merge attempt" }).elements()).toHaveLength(
      0
    );
  });
});
