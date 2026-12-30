import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { userEvent } from "vitest/browser";

import { SchemaMigrationsTabContent } from "@/pages/schema-migrations/schema-migrations-tab-content";

import { queryClient } from "@/shared/api/rest/client";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { getBranchActionState } from "@/entities/branches/domain/use-cases/get-branch-action-state";
import { rebaseBranch } from "@/entities/branches/domain/use-cases/rebase-branch";
import { useBranchStatus } from "@/entities/branches/ui/hooks/use-branch-status";
import { useDefaultBranch } from "@/entities/branches/ui/hooks/use-default-branch";
import { updateDiff } from "@/entities/diff/domain/use-cases/update-diff";
import { hasGlobalPermission } from "@/entities/permission/domain/use-cases/has-global-permission";
import { calculateBeforeMergeResultFromApi } from "@/entities/schema-changes/api/calculate-before-merge-result-from-api";
import { getBeforeMergeDataValidationsFromApi } from "@/entities/schema-changes/api/get-before-merge-data-validations-from-api";
import {
  getBeforeMergeDataFailingNodesFromApi,
  getBeforeMergeFailingNodesFromApi,
} from "@/entities/schema-changes/api/get-before-merge-failing-nodes-from-api";
import { getBeforeMergeResultFromApi } from "@/entities/schema-changes/api/get-before-merge-result-from-api";
import { getBeforeMergeStepsFromApi } from "@/entities/schema-changes/api/get-before-merge-steps-from-api";
import { getMergeApplicationFromApi } from "@/entities/schema-changes/api/get-merge-application-from-api";
import { getSchemaChangeFromApi } from "@/entities/schema-changes/api/get-schema-change-from-api";
import { getSchemaChangeOperationCountsFromApi } from "@/entities/schema-changes/api/get-schema-change-operation-counts-from-api";
import { getSchemaChangeOperationsFromApi } from "@/entities/schema-changes/api/get-schema-change-operations-from-api";
import { getSchemaChangesFromApi } from "@/entities/schema-changes/api/get-schema-changes-from-api";
import { getStagedSchemaChangeFromApi } from "@/entities/schema-changes/api/get-staged-schema-change-from-api";
import { schemaChangesQueryKeys } from "@/entities/schema-changes/ui/queries/schema-change.query-keys";

import {
  createPendingResponse,
  openPage,
} from "../../../../tests/components/application-query-client";
import { render } from "../../../../tests/components/render";
import { initPointerTracking } from "../../../../tests/components/utils";
import {
  generateBeforeMergeDataFailingNodesApiResult,
  generateBeforeMergeFailingNodesApiResult,
  generateBeforeMergeMigrationWire,
  generateBeforeMergeResultApiResult,
  generateBeforeMergeResultWire,
  generateBeforeMergeStepsApiResult,
  generateBeforeMergeStepWire,
  generateBeforeMergeValidationWire,
  generateFailingNodeWires,
  generateMainOnBranchStepWire,
  generateWouldFailStepWire,
} from "../../../../tests/fake/before-merge-result";
import { generateBranch } from "../../../../tests/fake/branch";
import {
  generateDetailWire,
  generateOperationsApiResult,
  generateOperationWire,
  generateSchemaChangeApiResult,
  generateSchemaChangeOperation,
  generateSchemaChangesApiResult,
  generateStepWire,
  generateSummaryWire,
} from "../../../../tests/fake/schema-change";

vi.mock("@/entities/branches/domain/use-cases/get-branch-action-state");
vi.mock("@/entities/permission/domain/use-cases/has-global-permission");
vi.mock("@/entities/schema-changes/api/get-merge-application-from-api");
vi.mock("@/entities/schema-changes/api/get-staged-schema-change-from-api");
vi.mock("@/entities/authentication/ui/auth-provider");
vi.mock("@/entities/branches/domain/use-cases/rebase-branch");
vi.mock("@/entities/diff/domain/use-cases/update-diff");
vi.mock("@/entities/branches/ui/hooks/use-default-branch");
vi.mock("@/entities/branches/ui/hooks/use-branch-status");
vi.mock("@/entities/schema-changes/api/get-schema-changes-from-api");
vi.mock("@/entities/schema-changes/api/get-schema-change-from-api");
vi.mock("@/entities/schema-changes/api/get-schema-change-operations-from-api");
vi.mock("@/entities/schema-changes/api/get-schema-change-operation-counts-from-api");
vi.mock("@/entities/schema-changes/api/get-before-merge-result-from-api");
vi.mock("@/entities/schema-changes/api/get-before-merge-steps-from-api");
vi.mock("@/entities/schema-changes/api/get-before-merge-failing-nodes-from-api");
vi.mock("@/entities/schema-changes/api/calculate-before-merge-result-from-api");
vi.mock("@/entities/schema-changes/api/get-before-merge-data-validations-from-api");

const resultApiMock = vi.mocked(getBeforeMergeResultFromApi);
const failingNodesApiMock = vi.mocked(getBeforeMergeFailingNodesFromApi);
const calculateApiMock = vi.mocked(calculateBeforeMergeResultFromApi);

const SOURCE_BRANCH = "add-serial";

const CHECK_ACTION = /^(Run pre-merge schema checks|Check again)$/;
const OPERATION_TITLE = "Make shortname of LocationSite mandatory";

const OPERATIONS = [
  generateOperationWire({ position: 0 }),
  generateOperationWire({ position: 1, element_name: "serial", property_name: "label" }),
];
const SUMMARY_OPERATIONS = {
  count: OPERATIONS.length,
  edges: OPERATIONS.slice(0, 1).map((node) => ({ node })),
};
const NEWEST = generateSummaryWire({
  id: "change-2",
  name: "00002_serial",
  version: 2,
  operations: SUMMARY_OPERATIONS,
});
const OLDEST = generateSummaryWire({
  id: "change-1",
  name: "00001_serial",
  version: 1,
  operations: SUMMARY_OPERATIONS,
});

function mockHistory(summaries = [NEWEST, OLDEST]) {
  vi.mocked(getSchemaChangesFromApi).mockImplementation(async ({ scope }) =>
    generateSchemaChangesApiResult(
      scope === "MERGE" ? summaries.filter(({ status }) => status === "APPLIED") : summaries
    )
  );
  vi.mocked(getSchemaChangeFromApi).mockImplementation(async ({ schemaChangeId }) => {
    const summary = summaries.find(({ id }) => id === schemaChangeId);
    return generateSchemaChangeApiResult(
      summary
        ? generateDetailWire({
            ...summary,
            branch: SOURCE_BRANCH,
            steps: {
              count: 1,
              edges: [
                {
                  node: generateStepWire({
                    application: { ...generateStepWire().application, branch: SOURCE_BRANCH },
                  }),
                },
              ],
            },
          })
        : null
    );
  });
  vi.mocked(getSchemaChangeOperationsFromApi).mockImplementation(async ({ schemaChangeId }) =>
    generateOperationsApiResult(schemaChangeId, OPERATIONS)
  );
  vi.mocked(getSchemaChangeOperationCountsFromApi).mockImplementation(
    async ({ schemaChangeIds, branchName }) => ({
      data: {
        InfrahubSchemaChange: {
          edges: (branchName === SOURCE_BRANCH ? summaries : schemaChangeIds.map((id) => ({ id })))
            .filter(({ id }) => schemaChangeIds.includes(id))
            .map(({ id }) => ({ node: { id, operations: { count: OPERATIONS.length } } })),
        },
      },
    })
  );
}

function mockResult(wire: ReturnType<typeof generateBeforeMergeResultWire> | null) {
  resultApiMock.mockResolvedValue(generateBeforeMergeResultApiResult(wire));
}

function mockStagedSchema() {
  vi.mocked(getStagedSchemaChangeFromApi).mockResolvedValue({
    data: {
      InfrahubSchemaChange: {
        edges: [
          {
            node: {
              id: "staged",
              name: "add_serial",
              impact: null,
              steps: { count: 0, edges: [] },
            },
          },
        ],
      },
    },
  });
}

function renderProposedChangeTab() {
  return render(<SchemaMigrationsTabContent branchName={SOURCE_BRANCH} scope="MERGE" />);
}

function renderBranchTab() {
  return render(<SchemaMigrationsTabContent branchName={SOURCE_BRANCH} />);
}

describe("the result of the merge into the default branch", () => {
  const initialPath = window.location.pathname;

  beforeEach(() => {
    vi.resetAllMocks();
    vi.mocked(hasGlobalPermission).mockResolvedValue(true);
    vi.mocked(getBranchActionState).mockResolvedValue({ ongoingTaskCount: 0 });
    vi.mocked(getMergeApplicationFromApi).mockResolvedValue({
      data: { InfrahubSchemaChangeMergeApplication: null },
    });
    vi.mocked(getStagedSchemaChangeFromApi).mockResolvedValue({
      data: { InfrahubSchemaChange: { edges: [] } },
    });
    vi.mocked(useAuth).mockReturnValue({
      accessToken: "token",
      isAuthenticated: true,
      setToken: () => {},
      user: { id: "user-1" },
    });
    vi.mocked(useDefaultBranch).mockReturnValue(generateBranch({ name: "main", is_default: true }));
    vi.mocked(useBranchStatus).mockReturnValue("OPEN");
    mockHistory();
    calculateApiMock.mockResolvedValue({
      data: { SchemaChangeBeforeMergeResultCalculate: { ok: true, started: true } },
    });
  });

  afterEach(() => {
    queryClient.clear();
    window.history.replaceState(null, "", initialPath);
  });

  test("explains a deleted source branch without offering a retry", async () => {
    vi.mocked(useBranchStatus).mockReturnValue("NOT_FOUND");
    vi.mocked(getSchemaChangesFromApi).mockRejectedValue(
      new Error(`Branch: ${SOURCE_BRANCH} not found.`)
    );
    const component = await renderProposedChangeTab();

    await expect.element(component.getByText("Branch not available")).toBeVisible();
    await expect
      .element(component.getByRole("button", { name: "Try again" }))
      .not.toBeInTheDocument();
  });

  test("keeps a selected main revision on the merge result path through a recheck", async () => {
    mockHistory([]);
    mockResult(generateBeforeMergeResultWire({}, [generateMainOnBranchStepWire()]));
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const component = await render(
      <QueryClientProvider client={client}>
        <SchemaMigrationsTabContent branchName={SOURCE_BRANCH} scope="MERGE" />
      </QueryClientProvider>
    );
    const history = component.getByRole("complementary");
    await history.getByRole("button", { name: /^From main/ }).click();
    await history.getByRole("button", { name: /Add role to InfraDevice/ }).click();
    const article = component.getByRole("article");
    await expect.element(article.getByText(/Add role to InfraDevice/).first()).toBeVisible();

    mockResult(generateBeforeMergeResultWire({ status: "RUNNING" }, []));
    await component.getByRole("button", { name: "Check again" }).click();

    await expect.element(article).toMatchTextContent(/Checking for schema revisions from main/);
    expect(article.getByText(/no schema change with this ID/).elements()).toHaveLength(0);

    const queryKey = schemaChangesQueryKeys.beforeMerge({ branchName: SOURCE_BRANCH });
    mockResult(generateBeforeMergeResultWire({ status: "FAILED", error: "Worker stopped" }, []));
    await client.refetchQueries({ queryKey });
    await expect
      .element(article)
      .toMatchTextContent(
        /The pre-merge schema checks could not finish, so the schema revisions of main are not listed/
      );

    mockResult(generateBeforeMergeResultWire({}, []));
    await client.refetchQueries({ queryKey });
    await expect.element(article).toMatchTextContent(/no longer include this schema revision/);
    expect(getSchemaChangeFromApi).not.toHaveBeenCalledWith(
      expect.objectContaining({ branchName: SOURCE_BRANCH, schemaChangeId: "main-change-7" })
    );
  });

  test("leaves a pending check behind when switching branches without results", async () => {
    mockResult(null);
    const component = await renderProposedChangeTab();
    const button = component.getByRole("button", { name: "Run pre-merge schema checks" });
    await button.click();
    await vi.waitFor(() => expect(resultApiMock).toHaveBeenCalledTimes(2));
    await expect.element(button).toHaveAttribute("aria-disabled", "true");

    await component.rerender(<SchemaMigrationsTabContent branchName="another" scope="MERGE" />);

    await expect.element(button).toBeVisible();
    await expect.element(button).not.toHaveAttribute("aria-disabled", "true");
  });

  test("shows main's merge steps even when the branch has no schema changes", async () => {
    mockHistory([]);
    mockResult(generateBeforeMergeResultWire({}, [generateMainOnBranchStepWire()]));

    const component = await renderProposedChangeTab();

    await expect.element(component.getByText("No schema revisions on this branch")).toBeVisible();
    const history = component.getByRole("complementary");
    await history.getByRole("button", { name: /^From main/ }).click();
    await expect
      .element(history.getByRole("button", { name: /Add role to InfraDevice/ }))
      .toBeVisible();
  });

  test("opens and focuses a default-branch operation from the rebase panel on a branch with no revisions", async () => {
    mockHistory([]);
    mockResult(generateBeforeMergeResultWire({}, [generateMainOnBranchStepWire()]));
    const component = await renderProposedChangeTab();
    const band = component.getByRole("region", { name: "Merge into main" });
    await expect
      .element(band.getByText("1 schema revision → 2 operations → 1 migration").first())
      .toBeVisible();
    await band.getByRole("button", { name: "1 operation would change data" }).click();
    const row = component
      .getByRole("article")
      .getByRole("button", { name: new RegExp(OPERATION_TITLE) });
    await expect.element(row).toHaveAttribute("aria-expanded", "true");
    await expect.element(row).toHaveFocus();
  });

  test("retries failed operation counts on the rebase panel", async () => {
    mockResult(generateBeforeMergeResultWire({}, [generateMainOnBranchStepWire()]));
    vi.mocked(getSchemaChangeOperationCountsFromApi).mockRejectedValueOnce(new Error("Offline"));
    const component = await renderBranchTab();
    const band = component.getByRole("region", { name: "Merge into main" });
    await expect.element(band.getByText(/Could not load operation counts from main/)).toBeVisible();
    await band.getByRole("button", { name: "Try again" }).click();
    await expect
      .element(band.getByRole("list", { name: "Changes from main, operations by effect" }))
      .toBeVisible();
  });

  test("marks unread operations on the affected side without losing the other side", async () => {
    mockResult(
      generateBeforeMergeResultWire({}, [
        generateMainOnBranchStepWire(),
        generateBeforeMergeStepWire({ position: 1 }),
      ])
    );
    vi.mocked(getSchemaChangeOperationCountsFromApi).mockResolvedValue({
      data: { InfrahubSchemaChange: { edges: [] } },
    });
    const component = await renderBranchTab();
    const band = component.getByRole("region", { name: "Merge into main" });
    await expect.element(band.getByText("Operation counts unavailable")).toBeVisible();
    await expect
      .element(band.getByRole("list", { name: "Merge from this branch, operations by effect" }))
      .toBeVisible();
  });

  test("explains how to find changes from main before the first merge check", async () => {
    mockHistory([]);
    mockResult(null);
    const component = await renderProposedChangeTab();
    await expect
      .element(
        component.getByText(
          "Run pre-merge schema checks to see which schema revisions from main the merge would apply."
        )
      )
      .toBeVisible();
  });

  test("shows on a proposed change that the merge would fail, when it was checked, and the result of each revision", async () => {
    // GIVEN
    mockResult(generateBeforeMergeResultWire({}, [generateWouldFailStepWire()]));

    // WHEN
    const component = await renderProposedChangeTab();

    // THEN
    await expect
      .element(component.getByText("Schema changes that the merge applies to main."))
      .not.toBeInTheDocument();
    const check = component.getByRole("region", { name: "Merge into main" });
    await expect
      .element(check)
      .toMatchTextContent("The merge into main would fail · 1 failed validation");
    await expect.element(check).toMatchTextContent(/Checked/);
    const history = component.getByRole("complementary");
    await expect
      .element(history.getByRole("button", { name: /00002/ }))
      .toMatchTextContent("Would fail on main · 1 failed validation");
    await expect
      .element(history.getByRole("button", { name: /00001/ }))
      .toMatchTextContent("Not checked against main");
    await expect
      .element(component.getByRole("list", { name: "Result of the schema revision" }))
      .toMatchTextContent("Would become schema revision 00014 on main");
    expect(resultApiMock).toHaveBeenCalledWith(
      expect.objectContaining({ branchName: SOURCE_BRANCH })
    );
  });

  test("says where the merge would stop, and gives each row its place in the merge", async () => {
    // GIVEN
    mockResult(
      generateBeforeMergeResultWire({}, [
        generateWouldFailStepWire({
          id: "step-1",
          position: 0,
          schema_change: { id: "change-1", branch: SOURCE_BRANCH, version: 1 },
        }),
        generateBeforeMergeStepWire({ id: "step-2", position: 1 }),
      ])
    );

    // WHEN
    const component = await renderProposedChangeTab();

    // THEN
    const band = component.getByRole("region", { name: "Merge into main" });
    await expect
      .element(band)
      .toMatchTextContent("The merge into main would fail · 1 failed validation");
    await expect
      .element(band)
      .toMatchTextContent("The merge would stop at schema revision 00001 (1 of 2).");
    const history = component.getByRole("complementary");
    await expect
      .element(history.getByRole("button", { name: /00002/ }))
      .toMatchTextContent("2 of 2 in the merge");
    await expect
      .element(history.getByRole("button", { name: /00001/ }))
      .toMatchTextContent("1 of 2 in the merge");
  });

  test("selects the schema change where the merge would stop", async () => {
    // GIVEN
    mockResult(
      generateBeforeMergeResultWire({}, [
        generateWouldFailStepWire({
          id: "step-1",
          position: 0,
          schema_change: { id: "change-1", branch: SOURCE_BRANCH, version: 1 },
        }),
        generateBeforeMergeStepWire({ id: "step-2", position: 1 }),
      ])
    );
    const component = await renderProposedChangeTab();
    const band = component.getByRole("region", { name: "Merge into main" });

    // WHEN
    await band.getByRole("button", { name: "00001" }).click();

    // THEN
    expect(window.location.search).toBe("?schema_change=change-1");
  });

  test("links to a failing revision beyond the first history page", async () => {
    const page = Array.from({ length: 50 }, (_, i) =>
      generateSummaryWire({ id: `change-${51 - i}`, version: 51 - i })
    );
    let resolveOlder!: (page: ReturnType<typeof generateSchemaChangesApiResult>) => void;
    const older = new Promise<ReturnType<typeof generateSchemaChangesApiResult>>((resolve) => {
      resolveOlder = resolve;
    });
    vi.mocked(getSchemaChangesFromApi).mockImplementation(async ({ offset }) =>
      offset === 0 ? generateSchemaChangesApiResult(page, 51) : older
    );
    mockResult(
      generateBeforeMergeResultWire({}, [
        generateWouldFailStepWire({
          schema_change: { id: OLDEST.id, branch: SOURCE_BRANCH, version: 1 },
        }),
      ])
    );
    const component = await renderProposedChangeTab();
    await component
      .getByRole("region", { name: "Merge into main" })
      .getByRole("button", { name: "00001" })
      .click();
    resolveOlder(generateSchemaChangesApiResult([OLDEST], 51));
    await expect
      .element(component.getByRole("complementary").getByRole("button", { name: /00001/ }))
      .toHaveAttribute("aria-current", "true");
    expect(window.location.search).toBe("?schema_change=change-1");
  });

  test("counts the place where the merge would stop out of the schema changes of the branch, even when the result is read in part", async () => {
    // GIVEN
    const wire = generateBeforeMergeResultWire({}, [
      generateWouldFailStepWire({
        id: "step-1",
        position: 0,
        schema_change: { id: "change-1", branch: SOURCE_BRANCH, version: 1 },
      }),
    ]);
    mockResult({ ...wire, steps: { ...wire.steps, count: 60 } });

    // WHEN
    const component = await renderProposedChangeTab();

    // THEN
    await expect
      .element(component.getByRole("region", { name: "Merge into main" }))
      .toMatchTextContent("The merge would stop at schema revision 00001 (1 of 2).");
  });

  test("says how many schema changes after a refused one are not checked", async () => {
    // GIVEN
    mockResult(
      generateBeforeMergeResultWire({}, [
        generateBeforeMergeStepWire({
          id: "step-1",
          position: 0,
          status: "CONFLICT",
          error: "The attribute was renamed on main",
          schema_change: { id: "change-1", branch: SOURCE_BRANCH, version: 1 },
        }),
        generateBeforeMergeStepWire({ id: "step-2", position: 1, status: "NOT_CHECKED" }),
      ])
    );

    // WHEN
    const component = await renderProposedChangeTab();

    // THEN
    await expect
      .element(component.getByRole("region", { name: "Merge into main" }))
      .toMatchTextContent(
        "Merge into main is blockedThe merge would stop at schema revision 00001 (1 of 2). Infrahub did not check 1 later schema revision."
      );
  });

  test("does not give the place in the merge on the branch tab", async () => {
    // GIVEN
    mockResult(generateBeforeMergeResultWire());

    // WHEN
    const component = await renderBranchTab();

    // THEN
    await expect
      .element(component.getByRole("complementary").getByRole("button", { name: /00002/ }))
      .toBeVisible();
    await expect.element(component.getByText(/in the merge$/)).not.toBeInTheDocument();
  });

  test("says on a proposed change that the merge and each revision are not checked when no result is stored", async () => {
    // GIVEN
    mockResult(null);

    // WHEN
    const component = await renderProposedChangeTab();

    // THEN
    await expect
      .element(component.getByRole("region", { name: "Merge into main" }))
      .toMatchTextContent("Not checked against main");
    await expect
      .element(component.getByRole("complementary").getByText("Not checked against main"))
      .toHaveLength(2);
  });

  test("starts a new check of the merge with Run pre-merge schema checks, and reads the result again", async () => {
    // GIVEN
    mockResult(null);
    const component = await renderProposedChangeTab();

    // WHEN
    await component.getByRole("button", { name: "Run pre-merge schema checks" }).click();

    // THEN
    await vi.waitFor(() =>
      expect(calculateApiMock).toHaveBeenCalledWith({ branchName: SOURCE_BRANCH })
    );
    await vi.waitFor(() => expect(resultApiMock).toHaveBeenCalledTimes(2));
  });

  test.each([
    [
      true,
      "Data changed since the last pre-merge schema checks. Check again to refresh the results.",
    ],
    [
      null,
      "Infrahub could not confirm whether data changed since the last pre-merge schema checks. Check again to refresh the results.",
    ],
  ] as const)(
    "warns about the stored result when data_changed is %s",
    async (data_changed, text) => {
      mockResult(generateBeforeMergeResultWire({ data_changed }));
      const component = await renderBranchTab();
      const band = component.getByRole("region", { name: "Merge into main" });
      const time = band.getByRole("button", { name: /^Checked / });
      await expect.element(time).toBeVisible();
      await initPointerTracking(component.locator);
      await expect
        .element(component.getByRole("region", { name: "2 operations" }))
        .toMatchTextContent(/Last check:/);
      await expect.element(component.getByText(text)).not.toBeInTheDocument();
      await time.hover();
      await expect.element(component.getByRole("tooltip")).toMatchTextContent(text);
    }
  );

  test("shows a queued check and allows a replacement request", async () => {
    mockResult(generateBeforeMergeResultWire({ status: "WAITING", data_changed: null }, []));
    const component = await renderBranchTab();
    const band = component.getByRole("region", { name: "Merge into main" });
    await expect
      .element(band)
      .toMatchTextContent("Waiting for a worker to run the pre-merge schema checks for main…");
    await expect.element(band.getByRole("button", { name: "Check again" })).toBeEnabled();
  });

  test("says that the merge would pass", async () => {
    // GIVEN
    mockResult(generateBeforeMergeResultWire());

    // WHEN
    const component = await renderProposedChangeTab();

    // THEN
    await expect.element(component.getByText("The merge into main would pass")).toBeVisible();
    await expect
      .element(component.getByRole("complementary").getByText("Schema revision passes on main"))
      .toBeVisible();
    await expect.element(component.getByRole("button", { name: "Check again" })).toBeVisible();
  });

  test("says why the merge would be refused, and which revision the merge refuses", async () => {
    // GIVEN
    mockResult(
      generateBeforeMergeResultWire(
        { refusals: ["The default branch renamed description to notes."] },
        [
          generateBeforeMergeStepWire({
            status: "CONFLICT",
            error: "The default branch removed InfraPlatform.",
            target_version: null,
          }),
        ]
      )
    );

    // WHEN
    const component = await renderProposedChangeTab();

    // THEN
    await expect.element(component.getByText("Merge into main is blocked")).toBeVisible();
    await expect
      .element(component.getByText("The default branch renamed description to notes."))
      .toBeVisible();
    await expect
      .element(component.getByText("The merge is blocked. No schema revisions are listed."))
      .toBeVisible();
    const summary = component.getByRole("list", { name: "Result of the schema revision" });
    await expect.element(summary).toMatchTextContent("Blocked on main");
    await expect.element(summary).toMatchTextContent("The default branch removed InfraPlatform.");
  });

  test("describes a predicted failure in the past tense after data changes", async () => {
    // GIVEN
    mockResult(
      generateBeforeMergeResultWire({ data_changed: true }, [generateWouldFailStepWire()])
    );

    // WHEN
    const component = await renderProposedChangeTab();

    // THEN
    await expect
      .element(component.getByRole("region", { name: "Merge into main" }))
      .toMatchTextContent("At the last check, the merge into main would have failed");
    await expect
      .element(component.getByRole("complementary"))
      .toMatchTextContent("Would have failed on main at the last check");
  });

  test("says that the check is out of date, and opens what makes it so from the keyboard", async () => {
    // GIVEN
    mockResult(generateBeforeMergeResultWire({ out_of_date: true }));
    const component = await renderProposedChangeTab();
    const band = component.getByRole("region", { name: "Merge into main" });
    await expect
      .element(band.getByText("At the last check, the merge into main would have passed"))
      .toBeVisible();
    await expect
      .element(
        component
          .getByRole("complementary")
          .getByText("Would have passed on main at the last check")
      )
      .toBeVisible();
    const timestamp = band.getByRole("button", { name: /^Checked / });
    await timestamp.hover();
    await expect
      .element(component.getByRole("tooltip"))
      .toMatchTextContent(
        "The pre-merge schema checks are out of date. Check again to refresh the results."
      );
    await expect.element(band.getByText("Out of date")).toBeVisible();

    // WHEN
    band
      .getByRole("button", { name: "What makes the pre-merge schema checks out of date" })
      .element()
      .focus();
    await userEvent.keyboard("{Enter}");

    // THEN
    const explanation = component.getByRole("dialog", {
      name: "What makes the pre-merge schema checks out of date",
    });
    await expect
      .element(explanation)
      .toHaveTextContent(
        "The schema of the branch or main changedThe branch was rebasedA schema was staged or discarded on the branchThe branch selected for a schema conflict changed"
      );
  });

  test("says that the check could not finish, with its error", async () => {
    // GIVEN
    mockResult(generateBeforeMergeResultWire({ status: "FAILED", error: "Out of memory" }, []));

    // WHEN
    const component = await renderProposedChangeTab();

    // THEN
    await expect
      .element(component.getByText("The pre-merge schema checks for main could not finish"))
      .toBeVisible();
    await expect.element(component.getByText("Out of memory").first()).toBeVisible();
  });

  test("shows the objects that an operation would make fail, unlinked because the API does not say which branch holds them", async () => {
    // GIVEN
    mockResult(generateBeforeMergeResultWire({}, [generateWouldFailStepWire()]));
    failingNodesApiMock.mockResolvedValue(
      generateBeforeMergeFailingNodesApiResult(generateFailingNodeWires(2, 11), 12)
    );
    const component = await renderProposedChangeTab();
    const operations = component.getByRole("region", { name: "2 operations" });

    // WHEN
    await operations
      .getByRole("button", { name: new RegExp(OPERATION_TITLE) })
      .first()
      .click();

    // THEN
    await expect
      .element(operations.getByRole("button", { name: new RegExp(OPERATION_TITLE) }).first())
      .toMatchTextContent("1 validation would fail on main");
    await expect.element(component.getByText("device-01")).toBeVisible();
    expect(component.getByRole("link", { name: "device-01" }).elements()).toHaveLength(0);
    await expect
      .element(
        component.getByText(
          "The pre-merge schema checks recorded 12 of the 37 objects that would fail."
        )
      )
      .toBeVisible();
  });

  test("shows the next ten objects that an operation would make fail", async () => {
    // GIVEN
    mockResult(generateBeforeMergeResultWire({}, [generateWouldFailStepWire()]));
    failingNodesApiMock.mockResolvedValue(
      generateBeforeMergeFailingNodesApiResult(generateFailingNodeWires(2, 11), 12)
    );
    const component = await renderProposedChangeTab();
    const operations = component.getByRole("region", { name: "2 operations" });
    await operations
      .getByRole("button", { name: new RegExp(OPERATION_TITLE) })
      .first()
      .click();

    // WHEN
    await component
      .getByRole("navigation", { name: /Pages of the objects that fail/ })
      .getByRole("button", { name: "Next" })
      .click();

    // THEN
    await expect.element(component.getByText("device-11")).toBeVisible();
    expect(failingNodesApiMock).toHaveBeenCalledWith(
      expect.objectContaining({
        branchName: SOURCE_BRANCH,
        stepPosition: 0,
        validationPosition: 0,
        offset: 10,
        limit: 10,
      })
    );
  });

  test("shows an operation that the merge leaves out, and the objects another one would change on the default branch", async () => {
    // GIVEN
    mockResult(
      generateBeforeMergeResultWire({}, [
        generateBeforeMergeStepWire({
          left_out_operations: [
            {
              reason: "ALREADY_EXISTS_ON_DEFAULT_BRANCH",
              operation: generateSchemaChangeOperation({ position: 1 }),
            },
          ],
          migrations: { count: 1, edges: [{ node: generateBeforeMergeMigrationWire() }] },
        }),
      ])
    );

    // WHEN
    const component = await renderProposedChangeTab();

    // THEN
    const operations = component.getByRole("region", { name: "2 operations" });
    await expect
      .element(operations.getByRole("button", { name: new RegExp(OPERATION_TITLE) }).first())
      .toMatchTextContent("would change 120 objects on main");
    await expect.element(operations.getByText("left out on main")).toBeVisible();
  });

  test("lists the migrations that an operation would run on the default branch", async () => {
    // GIVEN
    mockResult(
      generateBeforeMergeResultWire({}, [
        generateBeforeMergeStepWire({
          left_out_operations: [
            {
              reason: "ALREADY_EXISTS_ON_DEFAULT_BRANCH",
              operation: generateSchemaChangeOperation({ position: 1 }),
            },
          ],
          migrations: { count: 1, edges: [{ node: generateBeforeMergeMigrationWire() }] },
        }),
      ])
    );
    const component = await renderProposedChangeTab();
    const operations = component.getByRole("region", { name: "2 operations" });

    // WHEN
    await operations
      .getByRole("button", { name: new RegExp(OPERATION_TITLE) })
      .first()
      .click();

    // THEN
    await expect.element(component.getByText("Migrations on main")).toBeVisible();
    await expect
      .element(component.getByText("would change 120 objects of InfraDevice"))
      .toBeVisible();
  });

  test("says why the merge leaves an operation out", async () => {
    // GIVEN
    mockResult(
      generateBeforeMergeResultWire({}, [
        generateBeforeMergeStepWire({
          left_out_operations: [
            {
              reason: "ALREADY_EXISTS_ON_DEFAULT_BRANCH",
              operation: generateSchemaChangeOperation({ position: 1 }),
            },
          ],
          migrations: { count: 1, edges: [{ node: generateBeforeMergeMigrationWire() }] },
        }),
      ])
    );
    const component = await renderProposedChangeTab();
    const operations = component.getByRole("region", { name: "2 operations" });
    await operations
      .getByRole("button", { name: new RegExp(OPERATION_TITLE) })
      .first()
      .click();

    // WHEN
    await operations.getByText("left out on main").click();

    // THEN
    await expect.element(component.getByText("This element already exists on main.")).toBeVisible();
  });

  test("shows the result of the whole merge and of each applied revision on the branch tab", async () => {
    // GIVEN
    mockResult(generateBeforeMergeResultWire({}, [generateWouldFailStepWire()]));

    // WHEN
    const component = await renderBranchTab();

    // THEN
    await expect
      .element(component.getByRole("region", { name: "Merge into main" }))
      .toMatchTextContent("The merge into main would fail · 1 failed validation");
    await expect
      .element(
        component.getByRole("complementary").getByText("Would fail on main · 1 failed validation")
      )
      .toBeVisible();
    expect(component.getByRole("button", { name: "Check again" }).elements()).toHaveLength(1);
  });

  test("names the default branch by its own name, in the band and in the result of each schema change", async () => {
    // GIVEN
    vi.mocked(useDefaultBranch).mockReturnValue(
      generateBranch({ name: "trunk", is_default: true })
    );
    mockResult(generateBeforeMergeResultWire({}, [generateWouldFailStepWire()]));

    // WHEN
    const component = await renderBranchTab();

    // THEN
    const band = component.getByRole("region", { name: "Merge into trunk" });
    await expect.element(band).toBeVisible();
    await expect
      .element(
        component.getByRole("list", { name: "Merge from this branch, operations by effect" })
      )
      .toBeVisible();
    expect(document.body.textContent).not.toMatch(/\bmain\b/);
  });

  test.each([
    [false, 0],
    [true, 1],
    [true, null],
  ] as const)(
    "guards rebase with permission %s and active rebase count %s",
    async (allowed, count) => {
      mockResult(generateBeforeMergeResultWire());
      vi.mocked(hasGlobalPermission).mockResolvedValue(allowed);
      if (count === null)
        vi.mocked(getBranchActionState).mockRejectedValue(new Error("Unavailable"));
      else vi.mocked(getBranchActionState).mockResolvedValue({ ongoingTaskCount: count });
      const component = await renderBranchTab();
      await expect.element(component.getByRole("button", { name: "Check again" })).toBeEnabled();
      await expect
        .element(component.getByRole("button", { name: "Rebase", exact: true }))
        .toBeDisabled();
    }
  );

  test.each([
    ["out of date", generateBeforeMergeResultWire({ out_of_date: true }), true],
    ["data changed", generateBeforeMergeResultWire({ data_changed: true }), true],
    ["current", generateBeforeMergeResultWire(), false],
    ["schema staged", generateBeforeMergeResultWire({ out_of_date: true }), false],
    [
      "already running",
      generateBeforeMergeResultWire({ id: "replacement", status: "RUNNING" }, []),
      false,
    ],
    ["never checked", null, false],
  ] as const)(
    "after a rebase, requests a new calculation only for stale checks (%s)",
    async (scenario, refreshed, shouldStart) => {
      mockResult(refreshed === null ? null : generateBeforeMergeResultWire());
      vi.mocked(rebaseBranch).mockResolvedValue({
        branch: generateBranch({ name: SOURCE_BRANCH }),
        relatedTaskId: null,
      });
      const component = await openPage(<SchemaMigrationsTabContent branchName={SOURCE_BRANCH} />);
      const rebase = component.getByRole("button", { name: "Rebase", exact: true });
      await expect.element(rebase).toBeEnabled();

      if (scenario === "schema staged") mockStagedSchema();
      mockResult(refreshed);
      await rebase.click();
      await vi.waitFor(() => expect(resultApiMock).toHaveBeenCalledTimes(shouldStart ? 3 : 2));
      if (scenario === "schema staged") {
        await expect.element(component.getByText("Merge into main is blocked")).toBeVisible();
      }
      await vi.waitFor(() => expect(updateDiff).toHaveBeenCalledWith(SOURCE_BRANCH));
      expect(calculateApiMock).toHaveBeenCalledTimes(shouldStart ? 1 : 0);
      if (shouldStart) expect(calculateApiMock).toHaveBeenCalledWith({ branchName: SOURCE_BRANCH });
    }
  );

  test("requests a new calculation after a rebase, also when the diff update is faster than the refreshed result", async () => {
    // GIVEN
    mockResult(generateBeforeMergeResultWire());
    vi.mocked(rebaseBranch).mockResolvedValue({
      branch: generateBranch({ name: SOURCE_BRANCH }),
      relatedTaskId: null,
    });
    vi.mocked(updateDiff).mockResolvedValue(undefined);
    const component = await openPage(<SchemaMigrationsTabContent branchName={SOURCE_BRANCH} />);
    const rebase = component.getByRole("button", { name: "Rebase", exact: true });
    await expect.element(rebase).toBeEnabled();
    const outOfDate = generateBeforeMergeResultApiResult(
      generateBeforeMergeResultWire({ out_of_date: true })
    );
    const refreshedResult = createPendingResponse<typeof outOfDate>();
    resultApiMock.mockReturnValueOnce(refreshedResult.response).mockResolvedValue(outOfDate);

    // WHEN
    await rebase.click();
    await vi.waitFor(() => expect(getStagedSchemaChangeFromApi).toHaveBeenCalledTimes(2));
    await new Promise((resolve) => setTimeout(resolve, 100));
    refreshedResult.respondWith(outOfDate);

    // THEN
    await vi.waitFor(() => expect(calculateApiMock).toHaveBeenCalledTimes(1));
    await vi.waitFor(() => expect(updateDiff).toHaveBeenCalledWith(SOURCE_BRANCH));
  });

  test("refreshes the diff after rebase and hides the previous verdict if the result cannot reload", async () => {
    mockResult(generateBeforeMergeResultWire());
    vi.mocked(rebaseBranch).mockResolvedValue({
      branch: generateBranch({ name: SOURCE_BRANCH }),
      relatedTaskId: null,
    });
    const component = await renderProposedChangeTab();
    const band = component.getByRole("region", { name: "Merge into main" });
    const verdict = band.getByText("The merge into main would pass");
    const revision = component
      .getByRole("complementary")
      .getByText("Schema revision passes on main");
    await expect.element(verdict).toBeVisible();
    await expect.element(revision).toBeVisible();
    resultApiMock.mockRejectedValueOnce(new Error("Unavailable"));
    await band.getByRole("button", { name: "Rebase", exact: true }).click();
    await vi.waitFor(() => expect(updateDiff).toHaveBeenCalledWith(SOURCE_BRANCH));
    expect(vi.mocked(rebaseBranch).mock.calls[0]?.[0]).toEqual(
      expect.objectContaining({ branchName: SOURCE_BRANCH })
    );
    await expect.element(band.getByText(/Could not load pre-merge schema checks/)).toBeVisible();
    expect(verdict.query()).toBeNull();
    expect(revision.query()).toBeNull();
    expect(calculateApiMock).not.toHaveBeenCalled();

    mockResult(generateBeforeMergeResultWire({ id: "replacement" }, [generateWouldFailStepWire()]));
    await band.getByRole("button", { name: "Try again" }).click();
    await expect.element(band.getByText(/The merge into main would fail/)).toBeVisible();
  });

  test("does not claim a cached staged schema still blocks the merge when refresh fails", async () => {
    mockResult(generateBeforeMergeResultWire());
    mockStagedSchema();
    vi.mocked(rebaseBranch).mockResolvedValue({
      branch: generateBranch({ name: SOURCE_BRANCH }),
      relatedTaskId: null,
    });
    const component = await renderProposedChangeTab();
    const band = component.getByRole("region", { name: "Merge into main" });
    const link = band.getByRole("link", { name: "staged schema" });
    await expect.element(link).toBeVisible();

    vi.mocked(getStagedSchemaChangeFromApi).mockRejectedValue(new Error("Unavailable"));
    await band.getByRole("button", { name: "Rebase", exact: true }).click();

    await expect.element(band.getByText(/could not verify whether/)).toBeVisible();
    expect(link.query()).toBeNull();
    expect(calculateApiMock).not.toHaveBeenCalled();
  });

  test("qualifies a passing check when the staged lookup fails and lets the user retry", async () => {
    mockResult(generateBeforeMergeResultWire());
    let fail!: (error: Error) => void;
    vi.mocked(getStagedSchemaChangeFromApi).mockReturnValueOnce(
      new Promise((_, reject) => {
        fail = reject;
      })
    );
    const component = await renderBranchTab();
    const band = component.getByRole("region", { name: "Merge into main" });
    await expect
      .element(band.getByText(/Reading the remaining pre-merge schema check results/))
      .toBeVisible();
    expect(band.getByText("The merge into main would pass").query()).toBeNull();
    fail(new Error("Unavailable"));
    await expect.element(band.getByText(/could not verify whether/)).toBeVisible();
    await band.getByRole("button", { name: "Try again" }).click();
    await expect.element(band.getByText("The merge into main would pass")).toBeVisible();
  });

  test("distinguishes an empty default branch from a single failing branch change", async () => {
    mockResult(generateBeforeMergeResultWire({}, [generateWouldFailStepWire()]));
    const component = await renderBranchTab();
    const steps = component.getByRole("list", { name: "The merge runs in two steps" });
    await expect.element(steps.getByText("No schema revisions from main")).toBeVisible();
    await expect.element(steps.getByText("1 schema revision", { exact: true })).toBeVisible();
    await expect
      .element(steps.getByRole("list", { name: "Merge from this branch, operations by effect" }))
      .toMatchTextContent("1 would fail");
  });

  test("shows both empty states when the merge has no schema changes", async () => {
    mockResult(generateBeforeMergeResultWire({}, []));
    const component = await renderProposedChangeTab();
    const steps = component.getByRole("list", { name: "The merge runs in two steps" });
    await expect.element(steps.getByText("No schema revisions from main")).toBeVisible();
    await expect.element(steps.getByText("No schema revisions from the branch")).toBeVisible();
  });

  test("keeps the stale result notice when neither direction has changes", async () => {
    mockResult(generateBeforeMergeResultWire({ out_of_date: true }, []));
    const component = await renderProposedChangeTab();
    await expect.element(component.getByText(/Out of date/)).toBeVisible();
  });

  test("counts the operations of the merge by their outcome on the default branch", async () => {
    // GIVEN
    mockResult(
      generateBeforeMergeResultWire({}, [
        generateWouldFailStepWire(),
        generateBeforeMergeStepWire({
          id: "before-merge-step-2",
          position: 1,
          schema_change: { id: "change-1", branch: SOURCE_BRANCH, version: 1 },
          left_out_operations: [
            {
              reason: "ALREADY_EXISTS_ON_DEFAULT_BRANCH",
              operation: generateSchemaChangeOperation({ position: 0 }),
            },
          ],
        }),
      ])
    );

    // WHEN
    const component = await renderBranchTab();

    // THEN
    const outcomes = component.getByRole("list", {
      name: "Merge from this branch, operations by effect",
    });
    await expect
      .element(outcomes.getByRole("button", { name: "1 operation would fail" }))
      .toBeVisible();
    await expect
      .element(outcomes.getByRole("button", { name: "2 operations with no data change" }))
      .toBeVisible();
    await expect
      .element(outcomes.getByRole("button", { name: "1 operation left out" }))
      .toBeVisible();
    expect(outcomes.getByRole("button").elements()).toHaveLength(3);
  });

  test("shows the operations whose migrations the check did not count in their own section", async () => {
    // GIVEN
    mockResult(
      generateBeforeMergeResultWire({}, [
        generateBeforeMergeStepWire({
          migrations: {
            count: 1,
            edges: [{ node: generateBeforeMergeMigrationWire({ kind_counts: null }) }],
          },
        }),
      ])
    );

    // WHEN
    const component = await renderBranchTab();

    // THEN
    const outcomes = component.getByRole("list", {
      name: "Merge from this branch, operations by effect",
    });
    await expect
      .element(outcomes.getByRole("button", { name: "1 operation not counted" }))
      .toBeVisible();
  });

  function mockLeftOutOperation() {
    mockResult(
      generateBeforeMergeResultWire({}, [
        generateBeforeMergeStepWire(),
        generateBeforeMergeStepWire({
          id: "before-merge-step-2",
          position: 1,
          schema_change: { id: "change-1", branch: SOURCE_BRANCH, version: 1 },
          left_out_operations: [
            {
              reason: "ALREADY_EXISTS_ON_DEFAULT_BRANCH",
              operation: generateSchemaChangeOperation({ position: 1 }),
            },
          ],
        }),
      ])
    );
  }

  test("drops an operation target when the reader leaves before its row loads", async () => {
    mockLeftOutOperation();
    let finishPage!: () => void;
    const pending = new Promise<void>((resolve) => {
      finishPage = resolve;
    });
    vi.mocked(getSchemaChangeOperationsFromApi).mockImplementation(async ({ schemaChangeId }) => {
      if (schemaChangeId === OLDEST.id) await pending;
      return generateOperationsApiResult(schemaChangeId, OPERATIONS);
    });
    const component = await renderBranchTab();
    const history = component.getByRole("complementary");
    const oldest = history.getByRole("button", { name: /00001/ });
    const newest = history.getByRole("button", { name: /00002/ });
    await component.getByRole("button", { name: "1 operation left out" }).click();
    await expect.element(oldest).toHaveAttribute("aria-current", "true");

    await newest.click();
    await expect.element(newest).toHaveAttribute("aria-current", "true");
    finishPage();
    await oldest.click();

    await expect.element(oldest).toHaveAttribute("aria-current", "true");
    const row = component
      .getByRole("article")
      .getByRole("button", { name: /LocationSite\.serial/ });
    await expect.element(row).toHaveAttribute("aria-expanded", "false");
    await expect.element(row).not.toHaveFocus();
  });

  test("opens the first revision with an outcome at its operation when its section is pressed", async () => {
    // GIVEN
    mockLeftOutOperation();
    const component = await renderBranchTab();

    // WHEN
    await component.getByRole("button", { name: "1 operation left out" }).click();

    // THEN
    await expect
      .element(component.getByRole("complementary").getByRole("button", { name: /00001/ }))
      .toHaveAttribute("aria-current", "true");
    const row = component
      .getByRole("region", { name: "2 operations" })
      .getByRole("button", { name: /LocationSite\.serial/ });
    await expect.element(row).toHaveAttribute("aria-expanded", "true");
    await expect.element(row).toHaveFocus();
  });

  test("offers to check the merge on the branch tab when no result is stored, and lists no result in the history", async () => {
    // GIVEN
    mockResult(null);

    // WHEN
    const component = await renderBranchTab();

    // THEN
    const summary = component.getByRole("list", { name: "Result of the schema revision" });
    await expect.element(summary).toMatchTextContent("Not checked against main");
    await expect
      .element(
        component
          .getByRole("region", { name: "Merge into main" })
          .getByRole("button", { name: "Run pre-merge schema checks" })
      )
      .toBeVisible();
    expect(summary.getByRole("button", { name: CHECK_ACTION }).elements()).toHaveLength(0);
    expect(component.getByRole("complementary").element().textContent).not.toMatch(/main/);
    expect(document.body.textContent).not.toMatch(
      /(passes|would fail|left out|blocked) on main|Would become \d/i
    );
  });

  test("clears a discarded staged blocker when checking again", async () => {
    mockStagedSchema();
    mockResult(generateBeforeMergeResultWire());
    const component = await renderBranchTab();
    const band = component.getByRole("region", { name: "Merge into main" });
    await expect.element(band.getByRole("link", { name: "staged schema" })).toBeVisible();
    vi.mocked(getStagedSchemaChangeFromApi).mockResolvedValue({
      data: { InfrahubSchemaChange: { edges: [] } },
    });
    mockResult(generateBeforeMergeResultWire({ id: "next" }));
    await band.getByRole("button", { name: "Check again" }).click();
    await expect.element(band.getByText("The merge into main would pass")).toBeVisible();
  });

  test("starts a new check of the merge from the overview on the branch tab", async () => {
    // GIVEN
    mockResult(generateBeforeMergeResultWire({}, [generateWouldFailStepWire()]));
    const component = await renderBranchTab();
    const band = component.getByRole("region", { name: "Merge into main" });

    // WHEN
    await band.getByRole("button", { name: "Check again" }).click();

    // THEN
    await vi.waitFor(() =>
      expect(calculateApiMock).toHaveBeenCalledWith({ branchName: SOURCE_BRANCH })
    );
    await vi.waitFor(() => expect(resultApiMock).toHaveBeenCalledTimes(2));
  });

  test.each(["MERGE_FAILED", "MERGING", "DELETING"] as const)(
    "keeps the saved result without offering another check while the branch is %s",
    async (status) => {
      vi.mocked(useBranchStatus).mockReturnValue(status);
      mockResult(generateBeforeMergeResultWire());
      const component = await renderProposedChangeTab();
      const band = component.getByRole("region", { name: "Merge into main" });
      await expect.element(band.getByText("The merge into main would pass")).toBeVisible();
      expect(band.getByRole("button", { name: "Check again" }).elements()).toHaveLength(0);
    }
  );

  test.each(["NEED_REBASE", "NEED_UPGRADE_REBASE"] as const)(
    "offers a merge check while the branch is %s",
    async (status) => {
      vi.mocked(useBranchStatus).mockReturnValue(status);
      mockResult(null);
      const component = await renderProposedChangeTab();
      await expect
        .element(component.getByRole("button", { name: "Run pre-merge schema checks" }))
        .toBeEnabled();
    }
  );

  test("recognizes a replacement check that finishes between polls with the same timestamp", async () => {
    const previous = generateBeforeMergeResultWire({}, [generateWouldFailStepWire()]);
    mockResult(previous);
    const component = await renderBranchTab();
    const band = component.getByRole("region", { name: "Merge into main" });
    const checkAgain = band.getByRole("button", { name: "Check again" });
    await expect.element(checkAgain).toBeEnabled();

    mockResult(
      generateBeforeMergeResultWire({ id: "replacement", calculated_at: previous.calculated_at })
    );
    await checkAgain.click();

    await expect.element(band.getByText("The merge into main would pass")).toBeVisible();
    await expect.element(checkAgain).not.toHaveAttribute("aria-disabled", "true");
  });

  test("sends one check when Check again is pressed again before the check shows", async () => {
    // GIVEN
    mockResult(generateBeforeMergeResultWire({}, [generateWouldFailStepWire()]));
    const component = await renderBranchTab();
    const checkAgain = component
      .getByRole("region", { name: "Merge into main" })
      .getByRole("button", { name: "Check again" });
    await checkAgain.click();
    await vi.waitFor(() => expect(calculateApiMock).toHaveBeenCalledTimes(1));

    // WHEN
    await checkAgain.click({ force: true });

    // THEN
    await expect.element(checkAgain).toHaveAttribute("aria-disabled", "true");
    expect(calculateApiMock).toHaveBeenCalledTimes(1);
  });

  test("waits while a check of the merge runs, with the button disabled", async () => {
    // GIVEN
    mockResult(generateBeforeMergeResultWire({ status: "RUNNING" }, []));

    // WHEN
    const component = await renderBranchTab();

    // THEN
    const band = component.getByRole("region", { name: "Merge into main" });
    await expect.element(band).toMatchTextContent("Running pre-merge schema checks for main…");
    await expect.element(band.getByRole("button", { name: "Check again" })).toBeDisabled();
    expect(band.getByText(/Running pre-merge schema checks/).elements()).toHaveLength(1);
  });

  test("says that no new check started when one is already waiting or running, or the branch is merging", async () => {
    // GIVEN
    mockResult(generateBeforeMergeResultWire({}, [generateWouldFailStepWire()]));
    calculateApiMock.mockResolvedValue({
      data: { SchemaChangeBeforeMergeResultCalculate: { ok: true, started: false } },
    });
    const component = await renderBranchTab();
    const band = component.getByRole("region", { name: "Merge into main" });

    // WHEN
    await band.getByRole("button", { name: "Check again" }).click();

    // THEN
    await expect
      .element(band.getByRole("status"))
      .toHaveTextContent("No new pre-merge schema checks started");
    await band.getByRole("button", { name: "Why no new pre-merge schema checks started" }).click();
    await expect
      .element(
        component.getByRole("dialog", { name: "Why no new pre-merge schema checks started" })
      )
      .toHaveTextContent(
        "Pre-merge schema checks for this branch are already waiting or running, or this branch is merging."
      );
    await expect.element(band.getByRole("button", { name: "Check again" })).toBeEnabled();
  });

  test("stops saying that no new check started once the check that was running ends", async () => {
    // GIVEN
    resultApiMock
      .mockResolvedValueOnce(
        generateBeforeMergeResultApiResult(
          generateBeforeMergeResultWire({ calculated_at: "2026-12-15T09:00:00Z" })
        )
      )
      .mockResolvedValueOnce(
        generateBeforeMergeResultApiResult(
          generateBeforeMergeResultWire(
            { status: "RUNNING", calculated_at: "2026-12-15T10:00:00Z" },
            []
          )
        )
      )
      .mockResolvedValue(
        generateBeforeMergeResultApiResult(
          generateBeforeMergeResultWire({ calculated_at: "2026-12-15T10:01:00Z" })
        )
      );
    calculateApiMock.mockResolvedValue({
      data: { SchemaChangeBeforeMergeResultCalculate: { ok: true, started: false } },
    });
    const component = await renderBranchTab();
    const band = component.getByRole("region", { name: "Merge into main" });
    await band.getByRole("button", { name: "Check again" }).click();
    await expect.element(band.getByText(/^No new pre-merge schema checks started/)).toBeVisible();

    // WHEN
    await expect
      .element(band.getByText("The merge into main would pass"), { timeout: 10_000 })
      .toBeVisible();

    // THEN
    expect(band.getByText(/^No new pre-merge schema checks started/).elements()).toHaveLength(0);
  });

  test("reads the result again when the request that starts a check fails", async () => {
    // GIVEN
    mockResult(generateBeforeMergeResultWire());
    calculateApiMock.mockRejectedValue(new Error("Could not submit the workflow."));
    const component = await renderBranchTab();
    const band = component.getByRole("region", { name: "Merge into main" });

    // WHEN
    await band.getByRole("button", { name: "Check again" }).click();

    // THEN
    await expect
      .element(band.getByRole("alert"))
      .toHaveTextContent(
        "Could not start the pre-merge schema checks: Could not submit the workflow."
      );
    await vi.waitFor(() => expect(resultApiMock).toHaveBeenCalledTimes(2));
  });

  test("says what a running check of the merge is doing", async () => {
    // GIVEN
    mockResult(
      generateBeforeMergeResultWire(
        { status: "RUNNING", stage: "Updating the diff of the branch" },
        []
      )
    );

    // WHEN
    const component = await renderBranchTab();

    // THEN
    await expect
      .element(component.getByRole("region", { name: "Merge into main" }))
      .toMatchTextContent(
        "Running pre-merge schema checks for main…Updating the diff of the branch"
      );
  });

  test("links a check of the merge that could not finish to the log of its task", async () => {
    // GIVEN
    mockResult(
      generateBeforeMergeResultWire(
        { status: "FAILED", error: "Stopped at: Counting migrations", task_id: "task-42" },
        []
      )
    );

    // WHEN
    const component = await renderBranchTab();

    // THEN
    const link = component
      .getByRole("region", { name: "Merge into main" })
      .getByRole("link", { name: "View the task log" });
    await expect.element(link).toHaveAttribute("href", expect.stringContaining("task-42"));
  });

  test("says which data validations of the branch would fail on the default branch, named as it is, with their objects unlinked", async () => {
    // GIVEN
    vi.mocked(useDefaultBranch).mockReturnValue(
      generateBranch({ name: "trunk", is_default: true })
    );
    mockResult(
      generateBeforeMergeResultWire({
        data_validations: {
          count: 2,
          edges: [
            { node: generateBeforeMergeValidationWire({ id: "data-1", causes: [] }) },
            {
              node: generateBeforeMergeValidationWire({
                id: "data-2",
                position: 1,
                path: "schema/InfraDevice/name/unique",
                constraint_name: "attribute.unique.update",
                result: "FAILED",
                causes: [],
                failing_nodes: {
                  count: 2,
                  hidden_count: 0,
                  total: 2,
                  edges: generateFailingNodeWires(2).map((node) => ({ node })),
                },
              }),
            },
          ],
        },
      })
    );
    const component = await renderBranchTab();
    const band = component.getByRole("region", { name: "Merge into trunk" });

    // WHEN
    await band.getByRole("button", { name: "Details", exact: true }).click();

    // THEN
    await expect
      .element(band)
      .toMatchTextContent("The merge into trunk would fail · 1 failed validation");
    await expect.element(band).toMatchTextContent("1 of 2 data validations would fail on trunk");
    band.getByRole("button", { name: "About data validations" }).element().focus();
    await userEvent.keyboard("{Enter}");
    await expect
      .element(component.getByRole("dialog", { name: "About data validations" }))
      .toMatchTextContent("data changes on this branch would meet the constraints on trunk");
    await userEvent.keyboard("{Escape}");
    await expect.element(band.getByText("schema/InfraDevice/name/unique")).toBeVisible();
    await expect.element(band.getByText("device-01")).toBeVisible();
    expect(band.getByRole("link", { name: "device-01" }).elements()).toHaveLength(0);
  });

  test("shows the next ten objects that fail a data validation", async () => {
    // GIVEN
    mockResult(
      generateBeforeMergeResultWire({
        data_validations: {
          count: 1,
          edges: [
            {
              node: generateBeforeMergeValidationWire({
                id: "data-1",
                result: "FAILED",
                causes: [],
                failing_nodes: {
                  count: 12,
                  hidden_count: 0,
                  total: 12,
                  edges: generateFailingNodeWires(10).map((node) => ({ node })),
                },
              }),
            },
          ],
        },
      })
    );
    vi.mocked(getBeforeMergeDataFailingNodesFromApi).mockResolvedValue(
      generateBeforeMergeDataFailingNodesApiResult(generateFailingNodeWires(2, 11), 12)
    );
    const component = await renderBranchTab();
    const band = component.getByRole("region", { name: "Merge into main" });
    await band.getByRole("button", { name: "Details", exact: true }).click();

    // WHEN
    await band
      .getByRole("navigation", { name: /Pages of the objects that fail/ })
      .getByRole("button", { name: "Next" })
      .click();

    // THEN
    await expect.element(band.getByText("device-11")).toBeVisible();
    expect(getBeforeMergeDataFailingNodesFromApi).toHaveBeenCalledWith(
      expect.objectContaining({ validationPosition: 0, offset: 10, limit: 10 })
    );
  });

  test("says that a newer check replaced the result when a later page of failing objects comes from it", async () => {
    // GIVEN
    mockResult(generateBeforeMergeResultWire({}, [generateWouldFailStepWire()]));
    failingNodesApiMock.mockResolvedValue(
      generateBeforeMergeFailingNodesApiResult(
        generateFailingNodeWires(2, 11),
        12,
        "before-merge-2"
      )
    );
    const component = await renderProposedChangeTab();
    const operations = component.getByRole("region", { name: "2 operations" });
    await operations
      .getByRole("button", { name: new RegExp(OPERATION_TITLE) })
      .first()
      .click();

    // WHEN
    await component
      .getByRole("navigation", { name: /Pages of the objects that fail/ })
      .getByRole("button", { name: "Next" })
      .click();

    // THEN
    await expect
      .element(
        component.getByText(
          "Could not load the failing objects: The pre-merge schema checks returned a new result while this one was loading. Check again."
        )
      )
      .toBeVisible();
    expect(component.getByText("device-11").elements()).toHaveLength(0);

    mockResult(generateBeforeMergeResultWire({ id: "before-merge-2" }));
    await component.getByRole("button", { name: "Try again" }).click();
    await expect.element(component.getByText("The merge into main would pass")).toBeVisible();
    expect(component.getByText(/Could not load the failing objects/).query()).toBeNull();
  });

  test("qualifies failures on a partial page and explains when every failing object is hidden", async () => {
    mockResult(
      generateBeforeMergeResultWire({
        data_validations: {
          count: 51,
          edges: Array.from({ length: 50 }, (_, position) => ({
            node: generateBeforeMergeValidationWire({
              id: String(position),
              position,
              result: position === 0 ? "FAILED" : "PASSED",
              causes: [],
              failing_nodes: { count: 0, total: 1, hidden_count: 1, edges: [] },
            }),
          })),
        },
      })
    );
    vi.mocked(getBeforeMergeDataValidationsFromApi).mockRejectedValue(
      new Error("Page unavailable")
    );
    const component = await renderBranchTab();
    const band = component.getByRole("region", { name: "Merge into main" });
    await expect
      .element(band.getByText("The merge into main would fail · at least 1 failed validation"))
      .toBeVisible();
    await expect
      .element(band.getByText(/At least 1 of 51 data validations would fail/))
      .toBeVisible();
    await band.getByRole("button", { name: "Details", exact: true }).click();
    await expect.element(band.getByText(/1 object not listed/)).toBeVisible();
  });

  test("keeps the proposed change overview visible while more validations load and if they fail", async () => {
    // GIVEN
    const validationCount = 60;
    mockResult(
      generateBeforeMergeResultWire({
        data_validations: {
          count: validationCount,
          edges: Array.from({ length: 50 }, (_, position) => ({
            node: generateBeforeMergeValidationWire({
              id: `data-${position}`,
              position,
              causes: [],
            }),
          })),
        },
      })
    );
    let rejectPage!: (error: Error) => void;
    vi.mocked(getBeforeMergeDataValidationsFromApi).mockReturnValueOnce(
      new Promise<never>((_, reject) => {
        rejectPage = reject;
      })
    );

    // WHEN
    const component = await renderProposedChangeTab();

    // THEN
    const band = component.getByRole("region", { name: "Merge into main" });
    await expect
      .element(band.getByText("Reading the remaining pre-merge schema check results…"))
      .toBeVisible();
    await expect.element(band.getByText("Changes from main", { exact: true })).toBeVisible();
    await expect.element(band.getByText("Merge from the branch", { exact: true })).toBeVisible();
    rejectPage(new Error("The server is unavailable"));
    await expect
      .element(band.getByText("Could not load all pre-merge schema check results for main"))
      .toBeVisible();
    await expect
      .element(band.getByText("50 of 60 data validations loaded. No failures found so far."))
      .toBeVisible();
    await expect
      .element(
        band
          .getByRole("alert")
          .getByText("Could not load all data validations: The server is unavailable")
      )
      .toBeVisible();
    await expect.element(band.getByRole("button", { name: "Check again" })).toBeVisible();
    expect(band.getByText("The merge into main would pass").elements()).toHaveLength(0);
    vi.mocked(getBeforeMergeDataValidationsFromApi).mockResolvedValue({
      data: {
        InfrahubSchemaChangeBeforeMergeResult: {
          id: "before-merge-1",
          data_validations: {
            count: validationCount,
            edges: Array.from({ length: 10 }, (_, i) => ({
              node: generateBeforeMergeValidationWire({
                id: `data-${50 + i}`,
                position: 50 + i,
                causes: [],
              }),
            })),
          },
        },
      },
    });
    await band.getByRole("button", { name: "Try again" }).click();
    await expect.element(band.getByText("The merge into main would pass")).toBeVisible();
    expect(resultApiMock).toHaveBeenCalledTimes(1);
  });

  test("counts operations and migrations separately for rebase and merge", async () => {
    // GIVEN
    vi.mocked(useDefaultBranch).mockReturnValue(
      generateBranch({ name: "trunk", is_default: true })
    );
    const mainStep = (position: number, status: "PASSES" | "CONFLICT" | "NOT_CHECKED") =>
      generateMainOnBranchStepWire({
        id: `main-${position}`,
        position,
        status,
        schema_change: { id: `trunk-change-${position}`, branch: "trunk", version: 7 + position },
      });
    mockResult(
      generateBeforeMergeResultWire({}, [
        mainStep(0, "PASSES"),
        mainStep(1, "CONFLICT"),
        mainStep(2, "NOT_CHECKED"),
        generateBeforeMergeStepWire({
          position: 3,
          migrations: { count: 1, edges: [{ node: generateBeforeMergeMigrationWire() }] },
        }),
      ])
    );

    // WHEN
    const component = await renderBranchTab();

    // THEN
    const band = component.getByRole("region", { name: "Merge into trunk" });
    const steps = band.getByRole("list", { name: "The merge runs in two steps" });
    await expect
      .element(steps.getByText("3 schema revisions → 6 operations → 1 migration"))
      .toBeVisible();
    await expect
      .element(steps.getByText("1 schema revision → 2 operations → 1 migration"))
      .toBeVisible();
    await expect.element(steps.getByText("1 passes")).not.toBeInTheDocument();
    await expect
      .element(steps.getByRole("list", { name: "Changes from trunk, operations by effect" }))
      .toMatchTextContent("4 not checked");
    expect(getSchemaChangeOperationCountsFromApi).toHaveBeenCalledWith({
      branchName: "trunk",
      schemaChangeIds: ["trunk-change-0", "trunk-change-1", "trunk-change-2"],
    });
    await expect.element(steps.getByText("1 schema revision", { exact: true })).toBeVisible();
  });

  test("lists the schema changes of main in a folded group of the history, and opens one there with its result on the objects of the branch", async () => {
    // GIVEN
    mockResult(
      generateBeforeMergeResultWire({}, [
        generateMainOnBranchStepWire({ position: 0 }),
        generateBeforeMergeStepWire({ position: 1 }),
      ])
    );
    const branchChange = vi.mocked(getSchemaChangeFromApi).getMockImplementation();
    vi.mocked(getSchemaChangeFromApi).mockImplementation(async (params) =>
      params.schemaChangeId === "main-change-7"
        ? generateSchemaChangeApiResult(
            generateDetailWire({
              id: "main-change-7",
              name: "00007_infradevice_role_add",
              summary: "Add role to InfraDevice",
              version: 7,
              branch: "main",
            })
          )
        : (branchChange?.(params) ?? generateSchemaChangeApiResult(null))
    );
    const component = await renderBranchTab();
    const history = component.getByRole("complementary");
    const group = history.getByRole("region", { name: "From main, not in this branch yet" });
    const groupButton = group.getByRole("button", { name: /^From main/ });
    await expect.element(groupButton).toHaveAttribute("aria-expanded", "false");
    expect(history.getByText("Add role to InfraDevice").elements()).toHaveLength(0);

    // WHEN
    await expect
      .element(component.getByRole("button", { name: "View in the history" }))
      .not.toBeInTheDocument();
    await groupButton.click();
    await group.getByRole("button", { name: /Add role to InfraDevice/ }).click();

    // THEN
    await expect.element(groupButton).toHaveAttribute("aria-expanded", "true");
    await expect
      .element(group.getByRole("button", { name: /Add role to InfraDevice/ }))
      .toHaveAttribute("aria-current", "true");
    const article = component.getByRole("article");
    await expect
      .element(article.getByRole("heading", { name: "Add role to InfraDevice" }))
      .toBeVisible();
    await expect.element(article.getByText("00007_infradevice_role_add")).toBeVisible();
    await expect.element(article.getByRole("link", { name: "Open on main" })).toBeVisible();
    await expect
      .element(article.getByRole("list", { name: "Result of the schema revision" }))
      .toMatchTextContent(
        "Passes on this branch's objects · 1 migration · would change 120 objects"
      );
    await expect.element(article.getByRole("heading", { name: /Would change data/ })).toBeVisible();
    await expect.element(article.getByRole("heading", { name: /No data change/ })).toBeVisible();
    await expect
      .element(article.getByRole("button", { name: new RegExp(OPERATION_TITLE) }))
      .toMatchTextContent("would change 120 objects");
  });

  test("loads later migrations and keeps unassigned migrations visible", async () => {
    // GIVEN
    mockResult(
      generateBeforeMergeResultWire({}, [
        generateMainOnBranchStepWire({
          migrations: {
            count: 2,
            edges: [{ node: generateBeforeMergeMigrationWire({ causes: [] }) }],
          },
        }),
      ])
    );
    vi.mocked(getBeforeMergeStepsFromApi).mockResolvedValue(
      generateBeforeMergeStepsApiResult(
        [
          generateMainOnBranchStepWire({
            migrations: {
              count: 2,
              edges: [{ node: generateBeforeMergeMigrationWire({ id: "later", causes: [] }) }],
            },
          }),
        ],
        1
      )
    );
    const component = await renderBranchTab();
    const history = component.getByRole("complementary");
    await history.getByRole("button", { name: /^From main/ }).click();
    await history.getByRole("button", { name: /Add role to InfraDevice/ }).click();
    const article = component.getByRole("article");
    await expect
      .element(article.getByText("would change 120 objects of InfraDevice").first())
      .toBeVisible();
    expect(article.getByText("1 more migration not shown").elements()).toHaveLength(0);
    expect(getBeforeMergeStepsFromApi).toHaveBeenCalledWith(
      expect.objectContaining({ migrationsOffset: 1 })
    );
  });

  test("labels default-branch revisions and their operations as historical after a rebase", async () => {
    mockResult(
      generateBeforeMergeResultWire({ out_of_date: true }, [generateMainOnBranchStepWire()])
    );
    const component = await renderBranchTab();
    const history = component.getByRole("complementary");
    await history.getByRole("button", { name: /^From main/ }).click();
    await history.getByRole("button", { name: /Add role to InfraDevice/ }).click();
    const article = component.getByRole("article");
    await expect
      .element(article.getByRole("list", { name: "Result of the schema revision" }))
      .toMatchTextContent(/Last check: Passes/);
    await expect
      .element(article.getByRole("button", { name: new RegExp(OPERATION_TITLE) }))
      .toMatchTextContent(/Last check:/);
    await expect.element(history).not.toMatchTextContent(/Not in this branch yet/);
  });

  test("folds the group again after selecting a change from main", async () => {
    // GIVEN
    mockResult(generateBeforeMergeResultWire({}, [generateMainOnBranchStepWire()]));
    const component = await renderBranchTab();
    const history = component.getByRole("complementary");
    await history.getByRole("button", { name: /^From main/ }).click();
    await history.getByRole("button", { name: /Add role to InfraDevice/ }).click();
    const groupButton = component
      .getByRole("complementary")
      .getByRole("button", { name: /^From main/ });

    // WHEN
    await groupButton.click();

    // THEN
    await expect.element(groupButton).toHaveAttribute("aria-expanded", "false");
  });

  test("reads operations from the named default branch but shows only the migrations planned on the proposed change's branch", async () => {
    // GIVEN
    vi.mocked(useDefaultBranch).mockReturnValue(
      generateBranch({ name: "trunk", is_default: true })
    );
    mockResult(
      generateBeforeMergeResultWire({}, [
        generateMainOnBranchStepWire({
          schema_change: { id: "main-change-7", branch: "trunk", version: 7 },
        }),
        generateBeforeMergeStepWire({ position: 1 }),
      ])
    );
    vi.mocked(getSchemaChangeOperationsFromApi).mockImplementation(async ({ schemaChangeId }) =>
      generateOperationsApiResult(schemaChangeId, [
        generateOperationWire({ position: 0 }, 3, ["APPLIED"]),
      ])
    );
    const component = await renderProposedChangeTab();
    const history = component.getByRole("complementary");
    await history.getByRole("button", { name: /^From trunk/ }).click();
    await history.getByRole("button", { name: /Add role to InfraDevice/ }).click();
    const article = component.getByRole("article");
    const operations = article.getByRole("region", { name: /1 operation on the branch's objects/ });
    const row = operations.getByRole("button", { name: new RegExp(OPERATION_TITLE) });

    // WHEN
    await row.click();

    // THEN
    expect(getSchemaChangeOperationsFromApi).toHaveBeenCalledWith(
      expect.objectContaining({ branchName: "trunk", schemaChangeId: "main-change-7" })
    );
    await expect.element(row).toMatchTextContent("1 migration");
    await expect
      .element(operations.getByRole("heading", { name: /Migrations on the branch's objects/ }))
      .toBeVisible();
    await expect
      .element(operations.getByText("would change 120 objects of InfraDevice"))
      .toBeVisible();
    expect(operations.getByText(/on trunk/i).elements()).toHaveLength(0);
  });

  test("says where the merge stops on the default branch, named as it is, and on the branch, and how many schema changes after each are not checked", async () => {
    // GIVEN
    vi.mocked(useDefaultBranch).mockReturnValue(
      generateBranch({ name: "trunk", is_default: true })
    );
    mockResult(
      generateBeforeMergeResultWire({}, [
        generateMainOnBranchStepWire({
          position: 0,
          status: "CONFLICT",
          error: "The default branch removed InfraDevice.role, which the branch changed.",
          schema_change: { id: "trunk-change-7", branch: "trunk", version: 7 },
          migrations: { count: 0, edges: [] },
        }),
        generateBeforeMergeStepWire({ id: "step-1", position: 1, status: "CONFLICT" }),
        generateBeforeMergeStepWire({
          id: "step-2",
          position: 2,
          status: "NOT_CHECKED",
          schema_change: { id: "change-1", branch: "add-serial", version: 1 },
        }),
      ])
    );

    // WHEN
    const component = await renderBranchTab();

    // THEN
    await expect
      .element(component.getByRole("region", { name: "Merge into trunk" }))
      .toMatchTextContent(
        "Merge into trunk is blockedThe merge would stop at trunk's schema revision 00007 (1 of 1) and at this branch's schema revision 00002 (1 of 2)."
      );
  });

  test("says why the check of the merge could not start", async () => {
    // GIVEN
    mockResult(null);
    calculateApiMock.mockRejectedValue(new Error("The server could not be reached."));
    const component = await renderBranchTab();

    // WHEN
    await component.getByRole("button", { name: "Run pre-merge schema checks" }).click();

    // THEN
    await expect
      .element(component.getByRole("alert"))
      .toHaveTextContent(
        "Could not start the pre-merge schema checks: The server could not be reached."
      );
  });

  test.each([
    ["MERGED" as const, "add-serial is merged into main, so its merge cannot be checked again."],
    [
      "NOT_FOUND" as const,
      "add-serial no longer exists, so its merge into main cannot be checked.",
    ],
  ])(
    "offers no check of the merge and shows no result on main when the branch is %s",
    async (status, reason) => {
      // GIVEN
      vi.mocked(useBranchStatus).mockReturnValue(status);
      mockResult(generateBeforeMergeResultWire({}, [generateWouldFailStepWire()]));

      // WHEN
      const component = await renderBranchTab();

      // THEN
      await expect
        .element(component.getByRole("region", { name: "Merge into main" }))
        .toMatchTextContent(reason);
      const summary = component.getByRole("list", { name: "Result of the schema revision" });
      await expect.element(summary).toBeVisible();
      expect(summary.getByText(/on main/).elements()).toHaveLength(0);
      expect(
        component
          .getByRole("complementary")
          .getByText(/on main/)
          .elements()
      ).toHaveLength(0);
      expect(component.getByRole("button", { name: CHECK_ACTION }).elements()).toHaveLength(0);
      expect(resultApiMock).not.toHaveBeenCalled();
    }
  );

  test("offers one check of the merge on a proposed change, above the history", async () => {
    // GIVEN
    mockResult(generateBeforeMergeResultWire());

    // WHEN
    const component = await renderProposedChangeTab();

    // THEN
    await expect.element(component.getByRole("button", { name: "Check again" })).toBeVisible();
    await expect
      .element(component.getByRole("list", { name: "Result of the schema revision" }))
      .toMatchTextContent("Schema revision passes on main");
    expect(component.getByRole("button", { name: "Check again" }).elements()).toHaveLength(1);
  });

  test("does not read a result for the default branch, which merges into no other branch", async () => {
    // GIVEN
    vi.mocked(useDefaultBranch).mockReturnValue(
      generateBranch({ name: SOURCE_BRANCH, is_default: true })
    );

    // WHEN
    const component = await renderBranchTab();

    // THEN
    await expect.element(component.getByRole("heading", { name: OPERATION_TITLE })).toBeVisible();
    expect(resultApiMock).not.toHaveBeenCalled();
    expect(component.getByRole("button", { name: CHECK_ACTION }).elements()).toHaveLength(0);
    expect(component.getByRole("region", { name: "Merge into main" }).elements()).toHaveLength(0);
  });
});
