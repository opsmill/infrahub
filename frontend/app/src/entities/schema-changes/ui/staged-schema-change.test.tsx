import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { useBranchStatus } from "@/entities/branches/ui/hooks/use-branch-status";
import { useDefaultBranch } from "@/entities/branches/ui/hooks/use-default-branch";
import { hasGlobalPermission } from "@/entities/permission/domain/use-cases/has-global-permission";
import { getSchemaHash } from "@/entities/schema/domain/use-cases/get-schema-hash";
import { useGetSchemaHash } from "@/entities/schema/ui/queries/get-schema-hash.query";
import { applyStagedSchemaChangeFromApi } from "@/entities/schema-changes/api/apply-staged-schema-change-from-api";
import { calculateStagedSchemaChangeImpactFromApi } from "@/entities/schema-changes/api/calculate-staged-schema-change-impact-from-api";
import { discardStagedSchemaChangeFromApi } from "@/entities/schema-changes/api/discard-staged-schema-change-from-api";
import { getBeforeMergeResultFromApi } from "@/entities/schema-changes/api/get-before-merge-result-from-api";
import { getSchemaChangeFromApi } from "@/entities/schema-changes/api/get-schema-change-from-api";
import { getSchemaChangeOperationMigrationsFromApi } from "@/entities/schema-changes/api/get-schema-change-operation-migrations-from-api";
import { getSchemaChangeOperationsFromApi } from "@/entities/schema-changes/api/get-schema-change-operations-from-api";
import { getStagedApplyProgressFromApi } from "@/entities/schema-changes/api/get-schema-change-step-migrations-from-api";
import { getSchemaChangesFromApi } from "@/entities/schema-changes/api/get-schema-changes-from-api";
import { getStagedSchemaChangeFromApi } from "@/entities/schema-changes/api/get-staged-schema-change-from-api";
import { getTaskDetailsTitle } from "@/entities/tasks/domain/use-cases/get-task-details-title";
import { isTaskFinished } from "@/entities/tasks/domain/use-cases/is-task-finished";
import { tasksQueryKeys } from "@/entities/tasks/ui/queries/tasks.query-keys";

import { render } from "../../../../tests/components/render";
import { initPointerTracking } from "../../../../tests/components/utils";
import { generateBranch } from "../../../../tests/fake/branch";
import {
  generateDetailWire,
  generateImpactStepWire,
  generateImpactWire,
  generateOperationMigrationEdge,
  generateOperationMigrationsApiResult,
  generateOperationsApiResult,
  generateOperationWire,
  generateSchemaChangeApiResult,
  generateSchemaChangeMigration,
  generateStepMigrationsApiResult,
  generateStepWire,
  generateSummaryWire,
  generateValidationWire,
} from "../../../../tests/fake/schema-change";
import { schemaChangesQueryKeys } from "./queries/schema-change.query-keys";
import { StagedSchemaPage } from "./staged-schema-page";

vi.mock("@/entities/tasks/domain/use-cases/get-task-details-title");
vi.mock("@/entities/tasks/domain/use-cases/is-task-finished");
vi.mock("@/entities/schema/domain/use-cases/get-schema-hash");
vi.mock("@/entities/schema-changes/api/get-before-merge-result-from-api");
vi.mock("@/entities/schema-changes/api/get-staged-schema-change-from-api");
vi.mock("@/entities/authentication/ui/auth-provider");
vi.mock("@/entities/branches/ui/hooks/use-default-branch");
vi.mock("@/entities/branches/ui/hooks/use-branch-status");
vi.mock("@/entities/permission/domain/use-cases/has-global-permission");
vi.mock("@/entities/schema-changes/api/get-schema-changes-from-api");
vi.mock("@/entities/schema-changes/api/get-schema-change-from-api");
vi.mock("@/entities/schema-changes/api/get-schema-change-operations-from-api");
vi.mock("@/entities/schema-changes/api/get-schema-change-operation-migrations-from-api");
vi.mock("@/entities/schema-changes/api/get-schema-change-step-migrations-from-api");
vi.mock("@/entities/schema-changes/api/apply-staged-schema-change-from-api");
vi.mock("@/entities/schema-changes/api/discard-staged-schema-change-from-api");
vi.mock("@/entities/schema-changes/api/calculate-staged-schema-change-impact-from-api");

const detailApiMock = vi.mocked(getSchemaChangeFromApi);
const applyApiMock = vi.mocked(applyStagedSchemaChangeFromApi);
const discardApiMock = vi.mocked(discardStagedSchemaChangeFromApi);
const calculateApiMock = vi.mocked(calculateStagedSchemaChangeImpactFromApi);

const BRANCH = "test-branch";
const STAGED_ID = "staged-1";

type DetailWire = ReturnType<typeof generateDetailWire>;
type ImpactWire = ReturnType<typeof generateImpactWire>;

const STAGED_SUMMARY = generateSummaryWire({
  id: STAGED_ID,
  name: "locationsite_shortname_update",
  status: "STAGED",
  version: null,
  applied_at: null,
  operations: {
    count: 2,
    edges: [{ node: generateOperationWire({ position: 0 }) }],
  },
});
const APPLIED_SUMMARY = generateSummaryWire({ id: "change-3", version: 3 });

const FAILED_VALIDATION = generateValidationWire({
  result: "FAILED",
  causes: [{ position: 0 }],
  failing_nodes: {
    count: 1,
    hidden_count: 0,
    total: 3,
    edges: [{ node: { id: "site-1", kind: "LocationSite", display_label: "par1", detail: null } }],
  },
});

const PLANNED_MIGRATIONS = {
  count: 2,
  edges: [
    {
      node: generateSchemaChangeMigration({
        id: "migration-1",
        migration_name: "node.attribute.remove",
        status: "PLANNED",
        kind_counts: [{ kind: "DcimDevice", node_count: 40, deleted_count: 38 }],
      }),
    },
    {
      node: generateSchemaChangeMigration({
        id: "migration-2",
        status: "PLANNED",
        kind_counts: [{ kind: "LocationSite", node_count: 12, deleted_count: 0 }],
      }),
    },
  ],
};

function stagedDetail(overrides: Partial<DetailWire> = {}): DetailWire {
  return generateDetailWire({
    ...STAGED_SUMMARY,
    branch: BRANCH,
    expected_version: 4,
    parent: { id: "change-3", name: "00003_x", branch: BRANCH, version: 3 },
    steps: { count: 0, edges: [] },
    impact: impactWith({}),
    ...overrides,
  });
}

function impactWith(overrides: Partial<ImpactWire>): ImpactWire {
  return generateImpactWire({
    steps: {
      count: 1,
      edges: [{ node: generateImpactStepWire({ migrations: PLANNED_MIGRATIONS }) }],
    },
    ...overrides,
  });
}

function impactWithFailures(...validations: ReturnType<typeof generateValidationWire>[]) {
  const step = generateImpactStepWire({
    status: "WOULD_FAIL",
    migrations: PLANNED_MIGRATIONS,
    validations: { count: validations.length, edges: validations.map((node) => ({ node })) },
  });
  return impactWith({ steps: { count: 1, edges: [{ node: step }] } });
}

const WOULD_FAIL_IMPACT = impactWithFailures(FAILED_VALIDATION);

function applyStep(status: "RUNNING" | "ROLLED_BACK", error: string | null = null) {
  return generateStepWire({
    id: "apply-step",
    status: status === "RUNNING" ? "RUNNING" : "ROLLED_BACK",
    error,
    application: {
      ...generateStepWire().application,
      type: "APPLY",
      status,
      branch: BRANCH,
      // An apply calculates the impact again after it starts, so the impact is newer than its start.
      at: "2026-12-15T08:59:58Z",
      updated_at: "2026-12-15T09:00:05Z",
      error,
    },
  });
}

function mockStaged(detail: DetailWire) {
  vi.mocked(getStagedSchemaChangeFromApi).mockResolvedValue({
    data: { InfrahubSchemaChange: { edges: detail.status === "STAGED" ? [{ node: detail }] : [] } },
  });
  detailApiMock.mockResolvedValue(generateSchemaChangeApiResult(detail));
  vi.mocked(getSchemaChangeOperationsFromApi).mockImplementation(async ({ schemaChangeId }) =>
    generateOperationsApiResult(schemaChangeId, [
      generateOperationWire({ position: 0 }, 1, ["PLANNED"]),
      generateOperationWire(
        { position: 1, operation_type: "ELEMENT_REMOVE", element_name: "legacy_code" },
        1,
        ["PLANNED"]
      ),
    ])
  );
  vi.mocked(getSchemaChangeOperationMigrationsFromApi).mockImplementation(
    async ({ schemaChangeId, operationOffset }) =>
      generateOperationMigrationsApiResult(schemaChangeId, operationOffset, [
        generateOperationMigrationEdge({ status: "PLANNED" }),
      ])
  );
  vi.mocked(getStagedApplyProgressFromApi).mockResolvedValue(
    generateStepMigrationsApiResult(STAGED_ID, "apply-step", [
      generateSchemaChangeMigration({ id: "m-1", status: "APPLIED" }),
      generateSchemaChangeMigration({ id: "m-2", status: "RUNNING" }),
      generateSchemaChangeMigration({ id: "m-3", status: "WAITING" }),
    ])
  );
}

function ActiveSchemaHash() {
  const { data } = useGetSchemaHash();
  return <output>{data}</output>;
}

function summaryRows(component: Awaited<ReturnType<typeof render>>) {
  return component.getByRole("list", { name: "Result of the schema change" });
}

describe("the staged schema change", () => {
  const initialPath = window.location.pathname;
  beforeEach(() => {
    vi.resetAllMocks();
    window.history.replaceState(null, "", "/staged-schema?branch=test-branch");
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
    vi.mocked(hasGlobalPermission).mockResolvedValue(true);
    vi.mocked(isTaskFinished).mockResolvedValue(false);
    vi.mocked(getTaskDetailsTitle).mockResolvedValue({
      id: "task-1",
      title: "Apply",
      state: "COMPLETED",
      available_actions: [],
    });
  });

  afterEach(() => {
    window.history.replaceState(null, "", initialPath);
  });

  test("shows the staged revision and its parent without loading history or merge impact", async () => {
    // GIVEN
    mockStaged(stagedDetail());

    // WHEN
    const component = await render(<StagedSchemaPage />);

    // THEN
    await expect
      .element(component.getByRole("article").getByText("Staged", { exact: true }))
      .toBeVisible();
    await expect
      .element(component.getByText("Becomes schema revision 00004 if applied now"))
      .toBeVisible();
    expect(component.getByText(/^0 runs?$/).elements()).toHaveLength(0);
    const parent = component.getByRole("link", { name: "00003" });
    await expect.element(parent).toBeVisible();
    const href = new URL(parent.element().getAttribute("href") ?? "", window.location.origin);
    expect(href.pathname).toBe("/schema-migrations");
    expect(href.searchParams.get("branch")).toBe(BRANCH);
    expect(href.searchParams.get("schema_change")).toBe("change-3");
    await expect
      .element(component.getByRole("list", { name: "Operations by effect" }))
      .toHaveTextContent("2 with no data change");
    expect(component.getByRole("complementary").elements()).toHaveLength(0);
    expect(component.getByRole("navigation").elements()).toHaveLength(0);
    expect(getSchemaChangesFromApi).not.toHaveBeenCalled();
    expect(getBeforeMergeResultFromApi).not.toHaveBeenCalled();
  });

  test.each<[string, Partial<DetailWire>, RegExp]>([
    ["ready", {}, /Ready to applyAll validations passed when the impact was calculated\./],
    [
      "would fail",
      { impact: WOULD_FAIL_IMPACT },
      /3 objects are missing shortnameSet a value on each object, then recalculate the impact before applying\.View failing objects/,
    ],
    [
      "fails a different constraint",
      {
        impact: impactWithFailures({
          ...FAILED_VALIDATION,
          constraint_name: "attribute.unique.update",
          path: "schema/LocationSite/shortname/unique",
          failing_nodes: { ...FAILED_VALIDATION.failing_nodes, total: 1 },
        }),
      },
      /1 object fails validationFix the affected objects/,
    ],
    [
      "waiting",
      { impact: impactWith({ status: "WAITING" }) },
      /Waiting for a worker to calculate the impact…/,
    ],
    [
      "calculating",
      { impact: impactWith({ status: "RUNNING" }) },
      /Calculating the impact…This calculation leaves the schema and data unchanged\./,
    ],
    [
      "calculating, with what the calculation is doing",
      { impact: impactWith({ status: "RUNNING", stage: "Counting the migrations" }) },
      /Calculating the impact… · Counting the migrationsThis calculation leaves the schema and data unchanged/,
    ],
    [
      "impact failed",
      { impact: impactWith({ status: "FAILED", error: "The calculation ran out of memory" }) },
      /The impact could not be calculatedThe calculation ran out of memory.*View the task log/,
    ],
    [
      "out of date",
      { impact: impactWith({ out_of_date: true }) },
      /The impact is out of dateThe schema on test-branch changed\. Recalculate the impact before applying\./,
    ],
    [
      "schema and data changed",
      { impact: impactWith({ out_of_date: true, data_changed: true }) },
      /The schema and data on test-branch changed\. Recalculate the impact before applying\./,
    ],
    [
      "invalid",
      {
        impact: impactWith({
          invalid_operations: [{ position: 1, reason: "ELEMENT_REMOVED", current_value: null }],
        }),
      },
      /The staged schema is invalid1 operation no longer fits the schema on test-branch\. Stage the schema files again or discard the staged schema\.View affected operations/,
    ],
    [
      "applying",
      { steps: { count: 1, edges: [{ node: applyStep("RUNNING") }] } },
      /Applying the staged schema…Changes take effect when all migrations succeed\.1 of 3 migrations completed/,
    ],
    [
      "apply failed",
      {
        steps: {
          count: 1,
          edges: [{ node: applyStep("ROLLED_BACK", "The pool LocationRack has no number left") }],
        },
      },
      /Apply failedRolled back\. The schema stays staged\.View the failed run/,
    ],
  ])("says where it stands when it is %s", async (_, overrides, expected) => {
    // GIVEN
    mockStaged(stagedDetail(overrides));

    // WHEN
    const component = await render(<StagedSchemaPage />);

    // THEN
    await expect
      .element(summaryRows(component).getByRole("listitem").first())
      .toMatchTextContent(expected);
  });

  test("explains staging when the branch has no staged schema", async () => {
    const component = await render(<StagedSchemaPage />);
    await expect.element(component.getByText("No staged schema")).toBeVisible();
    await expect
      .element(component.getByText("infrahubctl schema load --stage --branch BRANCH FILE"))
      .toBeVisible();
    expect(detailApiMock).not.toHaveBeenCalled();
  });

  test("keeps a failed lookup distinct from an empty branch and retries it", async () => {
    mockStaged(stagedDetail());
    vi.mocked(getStagedSchemaChangeFromApi).mockRejectedValueOnce(new Error("Unavailable"));
    const component = await render(<StagedSchemaPage />);
    await expect
      .element(component.getByText(/Could not load the staged schema: Unavailable/))
      .toBeVisible();
    await component.getByRole("button", { name: "Try again" }).click();
    await expect.element(summaryRows(component)).toMatchTextContent(/Ready to apply/);
  });

  test.each(["missing", "applied"])(
    "finds the replacement when the first staged revision is %s",
    async (status) => {
      const replacement = stagedDetail({ id: "replacement", name: "replacement_schema" });
      mockStaged(replacement);
      vi.mocked(getStagedSchemaChangeFromApi).mockResolvedValueOnce({
        data: { InfrahubSchemaChange: { edges: [{ node: stagedDetail() }] } },
      });
      detailApiMock.mockResolvedValueOnce(
        generateSchemaChangeApiResult(
          status === "missing"
            ? null
            : generateDetailWire({ ...APPLIED_SUMMARY, id: STAGED_ID, branch: BRANCH })
        )
      );

      const component = await render(<StagedSchemaPage />);

      await expect.element(component.getByText("replacement_schema")).toBeVisible();
      expect(detailApiMock.mock.calls.map(([params]) => params.schemaChangeId)).toEqual([
        STAGED_ID,
        "replacement",
      ]);
    }
  );

  test("does not read staged data for an anonymous visitor", async () => {
    vi.mocked(useAuth).mockReturnValue({
      isAuthenticated: false,
      user: null,
      accessToken: "",
      setToken: () => {},
    });
    const component = await render(<StagedSchemaPage />);
    await expect
      .element(component.getByText(/Sign in to view this branch’s staged schema/))
      .toBeVisible();
    expect(getStagedSchemaChangeFromApi).not.toHaveBeenCalled();
    expect(detailApiMock).not.toHaveBeenCalled();
  });

  test("says on which data the impact was calculated, what changed since, and what applying would do", async () => {
    // GIVEN
    mockStaged(stagedDetail({ impact: { ...WOULD_FAIL_IMPACT, data_changed: true } }));

    // WHEN
    const component = await render(<StagedSchemaPage />);

    // THEN
    const rows = summaryRows(component);
    await expect.element(rows).toMatchTextContent("Impact calculated on test-branch");
    await expect.element(rows).toMatchTextContent("Data changed since the calculation");
    await expect
      .element(rows)
      .toMatchTextContent("Applying would delete 38 values and change 52 objects");
    await expect.element(rows).toMatchTextContent("2 operations · 2 migrations");
  });

  test("does not add up overlapping object counts from multiple validations", async () => {
    const impact = impactWithFailures(FAILED_VALIDATION, {
      ...FAILED_VALIDATION,
      id: "another-validation",
    });
    mockStaged(stagedDetail({ impact }));

    const component = await render(<StagedSchemaPage />);
    const rows = summaryRows(component);
    await expect.element(rows.getByRole("link", { name: "View validation results" })).toBeVisible();
    await expect.element(rows).toMatchTextContent("Applying the staged schema would fail");
    await expect.element(rows).not.toMatchTextContent(/\d+ objects (fail validation|are missing)/);
  });

  test("links a failed calculation to the log of its task", async () => {
    // GIVEN
    mockStaged(stagedDetail({ impact: impactWith({ status: "FAILED", error: "Out of memory" }) }));

    // WHEN
    const component = await render(<StagedSchemaPage />);

    // THEN
    await expect
      .element(component.getByRole("link", { name: "View the task log" }))
      .toHaveAttribute("href", "/tasks/task-1?branch=test-branch");
  });

  test("asks to recalculate when Infrahub could not check whether data changed", async () => {
    // GIVEN
    mockStaged(stagedDetail({ impact: impactWith({ data_changed: null }) }));
    calculateApiMock.mockResolvedValue({
      data: { SchemaChangeStagedImpactCalculate: { ok: true, task: { id: "task-2" } } },
    });

    // WHEN
    const component = await render(<StagedSchemaPage />);
    const rows = summaryRows(component);
    await expect
      .element(rows)
      .toMatchTextContent(
        "Infrahub could not confirm whether data changed since the calculation. Recalculate the impact to refresh the results."
      );
    const actions = component.getByRole("button", { name: /Recalculate/ });
    expect(actions.all()).toHaveLength(1);
    await actions.click();

    // THEN
    await expect.poll(() => calculateApiMock).toHaveBeenCalledWith({ branchName: BRANCH });
  });

  test.each<[string, ImpactWire["invalid_operations"][number], string]>([
    [
      "was removed",
      { position: 1, reason: "ELEMENT_REMOVED", current_value: null },
      "no longer fits: the attribute was removed from the branch",
    ],
    [
      "already exists",
      { position: 1, reason: "ELEMENT_EXISTS", current_value: { name: "legacy_code" } },
      "no longer fits: the attribute already exists on the branch",
    ],
    [
      "has another value",
      { position: 1, reason: "VALUE_CHANGED", current_value: "S/N" },
      "no longer fits: the value changed on the branch to S/N",
    ],
  ])("says why an operation no longer fits when its element %s", async (_, invalid, expected) => {
    // GIVEN
    mockStaged(stagedDetail({ impact: impactWith({ invalid_operations: [invalid] }) }));

    // WHEN
    const component = await render(<StagedSchemaPage />);

    // THEN
    await expect
      .element(component.getByRole("button", { name: /Remove the attribute legacy_code/ }))
      .toHaveAccessibleName(new RegExp(`${expected}$`));
  });

  test.each([
    ["no impact", null],
    ["pending", generateImpactWire({ status: "RUNNING" })],
    ["invalid", generateImpactWire({ schema_error: "Invalid schema" })],
    ["failed", generateImpactWire({ status: "FAILED" })],
  ] as const)("does not claim a removal has no migration with %s", async (_, impact) => {
    mockStaged(stagedDetail({ impact }));
    vi.mocked(getSchemaChangeOperationsFromApi).mockResolvedValue(
      generateOperationsApiResult(STAGED_ID, [
        generateOperationWire(
          { position: 0, operation_type: "NODE_REMOVE", kind: "InventoryAsset" },
          0,
          []
        ),
      ])
    );
    const component = await render(<StagedSchemaPage />);
    const row = component.getByRole("button", { name: /Remove the kind InventoryAsset/ });
    await expect.element(row).toMatchTextContent(/not counted/);
    await expect
      .element(component.getByRole("list", { name: "Operations by effect" }))
      .toMatchTextContent("1 not counted");
    await row.click();
    await expect
      .element(component.getByText("No migration recorded for this operation."))
      .not.toBeInTheDocument();
  });

  test("shows a calculation failure within an unsuccessful apply", async () => {
    mockStaged(
      stagedDetail({
        steps: {
          count: 1,
          edges: [{ node: applyStep("ROLLED_BACK", "Impact calculation failed") }],
        },
        impact: generateImpactWire({ status: "FAILED", error: "Impact calculation failed" }),
      })
    );
    const component = await render(<StagedSchemaPage />);
    await expect
      .element(summaryRows(component))
      .toMatchTextContent(/Impact calculation failed on test-branch/);
  });

  test("opens the invalid operation on a later page without claiming a zero impact", async () => {
    mockStaged(
      stagedDetail({
        impact: impactWith({
          invalid_operations: [{ position: 50, reason: "ELEMENT_REMOVED", current_value: null }],
          steps: { count: 0, edges: [] },
        }),
      })
    );
    vi.mocked(getSchemaChangeOperationsFromApi).mockImplementation(
      async ({ schemaChangeId, offset }) =>
        generateOperationsApiResult(
          schemaChangeId,
          offset === 0
            ? Array.from({ length: 50 }, (_, position) =>
                generateOperationWire({ position, element_name: `field_${position}` })
              )
            : [
                generateOperationWire({
                  position: 50,
                  element_name: "legacy_code",
                  operation_type: "ELEMENT_REMOVE",
                }),
              ],
          51
        )
    );
    const component = await render(<StagedSchemaPage />);
    await component.getByRole("button", { name: "View affected operations" }).click();
    const row = component.getByRole("button", { name: /Remove the attribute legacy_code/ });
    await expect.element(row).toHaveAttribute("aria-expanded", "true");
    await expect.element(row).toHaveFocus();
    expect(summaryRows(component).element().textContent).not.toMatch(
      /Applying would change no data|0 migrations/
    );
  });

  test("reports unknown impact when a planned migration has no object counts", async () => {
    const step = generateImpactStepWire({
      migrations: {
        count: 1,
        edges: [{ node: generateSchemaChangeMigration({ kind_counts: null }) }],
      },
    });
    mockStaged(
      stagedDetail({ impact: impactWith({ steps: { count: 1, edges: [{ node: step }] } }) })
    );
    const component = await render(<StagedSchemaPage />);
    await expect
      .element(summaryRows(component))
      .toMatchTextContent("The data impact could not be fully counted.");
  });

  test("lists the operations that would fail first, with the words of what they would do", async () => {
    // GIVEN
    mockStaged(stagedDetail({ impact: WOULD_FAIL_IMPACT }));

    // WHEN
    const component = await render(<StagedSchemaPage />);

    // THEN
    await expect
      .element(component.getByRole("list", { name: "Operations by effect" }))
      .toMatchTextContent("1 would fail1 with no data change");
    const operations = component.getByRole("region", { name: "2 operations" });
    const sections = operations.getByRole("heading", { level: 3 });
    await expect.element(sections.nth(0)).toMatchTextContent("Would fail1");
    await expect.element(sections.nth(1)).toMatchTextContent("No data change1");
    await expect
      .element(operations.getByRole("button", { name: /Make shortname of LocationSite mandatory/ }))
      .toHaveAccessibleName(/1 validation would fail$/);
    await expect
      .element(component.getByRole("region", { name: "Validation results" }))
      .toMatchTextContent(/par1/);
    const help = "About staged schema validations";
    await component.getByRole("button", { name: help }).click();
    await expect
      .element(component.getByRole("dialog", { name: help }))
      .toMatchTextContent(`objects on ${BRANCH} meet a constraint in the staged schema`);
  });

  test("offers the first impact calculation when no impact exists", async () => {
    mockStaged(stagedDetail({ impact: null }));
    calculateApiMock.mockResolvedValue({
      data: { SchemaChangeStagedImpactCalculate: { ok: true, task: { id: "task-2" } } },
    });

    const component = await render(<StagedSchemaPage />);
    await component.getByRole("button", { name: /Calculate impact/ }).click();

    await expect
      .element(component.getByText("Calculating the impact", { exact: true }))
      .toBeVisible();
    expect(calculateApiMock).toHaveBeenCalledWith({ branchName: BRANCH });
  });

  test("offers Apply, Recalculate impact and Discard staged schema when it is ready", async () => {
    // GIVEN
    mockStaged(stagedDetail());

    // WHEN
    const component = await render(<StagedSchemaPage />);

    // THEN
    for (const name of [/Apply to the branch/, /Recalculate impact/, /Discard staged schema/]) {
      await expect.element(component.getByRole("button", { name })).toBeVisible();
      await expect
        .element(component.getByRole("button", { name }))
        .not.toHaveAttribute("aria-disabled");
    }
  });

  test("keeps Recalculate impact available while the impact is calculated, in case its task stopped", async () => {
    // GIVEN
    mockStaged(stagedDetail({ impact: impactWith({ status: "RUNNING" }) }));

    // WHEN
    const component = await render(<StagedSchemaPage />);

    // THEN
    await expect
      .element(component.getByRole("button", { name: /Recalculate impact/ }))
      .not.toHaveAttribute("aria-disabled");
    await expect
      .element(component.getByRole("button", { name: /Apply to the branch/ }))
      .toHaveAttribute("aria-disabled", "true");
  });

  test.each<[string, Partial<DetailWire>, string]>([
    [
      "would fail",
      { impact: WOULD_FAIL_IMPACT },
      "Resolve the issues below, then recalculate the impact.",
    ],
    ["has no impact", { impact: null }, "Calculate the impact first."],
    [
      "has an outdated impact",
      { impact: impactWith({ out_of_date: true }) },
      "Recalculate the impact first.",
    ],
    [
      "is invalid",
      {
        impact: impactWith({
          invalid_operations: [{ position: 1, reason: "VALUE_CHANGED", current_value: "S/N" }],
        }),
      },
      "Stage the schema files again or discard the staged schema.",
    ],
    [
      "is applied",
      { steps: { count: 1, edges: [{ node: applyStep("RUNNING") }] } },
      "The staged schema is being applied.",
    ],
  ])(
    "keeps Apply in place but unavailable when it %s, and says why",
    async (_, overrides, reason) => {
      // GIVEN
      mockStaged(stagedDetail(overrides));
      const component = await render(<StagedSchemaPage />);
      const apply = component.getByRole("button", { name: /Apply to the branch/ });
      // The operations load after the summary, so the button holds its place once they show.
      await expect
        .element(component.getByRole("list", { name: "Operations by effect" }))
        .toBeVisible();
      await initPointerTracking(component.locator);

      // WHEN
      await apply.hover();

      // THEN
      await expect.element(apply).toHaveAttribute("aria-disabled", "true");
      await expect.element(component.getByRole("tooltip")).toMatchTextContent(reason);
    }
  );

  test("keeps every action unavailable for a user who cannot manage the schema, and says why", async () => {
    // GIVEN
    vi.mocked(hasGlobalPermission).mockResolvedValue(false);
    mockStaged(stagedDetail());
    const component = await render(<StagedSchemaPage />);
    const discard = component.getByRole("button", { name: /Discard staged schema/ });
    await expect
      .element(component.getByRole("list", { name: "Operations by effect" }))
      .toBeVisible();
    await initPointerTracking(component.locator);

    // WHEN
    await discard.hover();

    // THEN
    await expect.element(discard).toHaveAttribute("aria-disabled", "true");
    await expect
      .element(component.getByRole("button", { name: /Apply to the branch/ }))
      .toHaveAttribute("aria-disabled", "true");
    await expect
      .element(component.getByRole("tooltip"))
      .toMatchTextContent("Ask an administrator for the permission to manage the schema.");
  });

  test.each([
    [
      "while the permissions load",
      () => vi.mocked(hasGlobalPermission).mockReturnValue(new Promise(() => {})),
      "Checking your permissions…",
    ],
    [
      "when the permissions could not be read",
      () =>
        vi.mocked(hasGlobalPermission).mockRejectedValue(new Error("The server is unavailable")),
      "Could not check your permissions: The server is unavailable",
    ],
    [
      "on a merged branch",
      () => vi.mocked(useBranchStatus).mockReturnValue("MERGED"),
      `${BRANCH} has already merged. You can no longer apply or discard its staged schema or recalculate the impact.`,
    ],
  ])("keeps every action unavailable %s, and says why", async (_, arrange, reason) => {
    // GIVEN
    arrange();
    mockStaged(stagedDetail());
    const component = await render(<StagedSchemaPage />);
    const discard = component.getByRole("button", { name: /Discard staged schema/ });
    await expect
      .element(component.getByRole("list", { name: "Operations by effect" }))
      .toBeVisible();
    await initPointerTracking(component.locator);

    // WHEN
    await discard.hover();

    // THEN
    await expect.element(discard).toHaveAttribute("aria-disabled", "true");
    await expect
      .element(component.getByRole("button", { name: /Apply to the branch/ }))
      .toHaveAttribute("aria-disabled", "true");
    await expect.element(component.getByRole("tooltip")).toMatchTextContent(reason);
  });

  test.each(["NEED_REBASE", "MERGING", "MERGE_FAILED"] as const)(
    "allows only discard on %s",
    async (status) => {
      vi.mocked(useBranchStatus).mockReturnValue(status);
      mockStaged(stagedDetail());
      const component = await render(<StagedSchemaPage />);
      for (const name of [/Apply to the branch/, /Recalculate impact/]) {
        await expect
          .element(component.getByRole("button", { name }))
          .toHaveAttribute("aria-disabled", "true");
      }
      await expect
        .element(component.getByRole("button", { name: "Discard staged schema" }))
        .toBeEnabled();
    }
  );

  test("applies the reviewed staged schema change once the user confirms", async () => {
    // GIVEN
    mockStaged(stagedDetail());
    applyApiMock.mockResolvedValue({
      data: { SchemaChangeStagedApply: { ok: true, task: { id: "task-1" } } },
    });
    const component = await render(<StagedSchemaPage />);

    // WHEN
    await component.getByRole("button", { name: /Apply to the branch/ }).click();
    await component.getByRole("dialog").getByRole("button", { name: "Apply" }).click();

    // THEN
    await expect
      .poll(() => applyApiMock)
      .toHaveBeenCalledWith({
        branchName: BRANCH,
        schemaChangeId: STAGED_ID,
      });
    await expect
      .element(component.getByText(`Applying the staged schema to ${BRANCH}`))
      .toBeVisible();
  });

  test.each([
    { stillRunning: true, impactTask: "task-1", recovery: true },
    { stillRunning: true, impactTask: "other-task", recovery: false },
    { stillRunning: true, impactTask: null, recovery: false },
    { stillRunning: false, impactTask: "task-1", recovery: false },
  ])(
    "offers recovery only for a running apply owned by the failed task ($stillRunning, $impactTask)",
    async ({ stillRunning, impactTask, recovery }) => {
      mockStaged(stagedDetail());
      applyApiMock.mockImplementation(async () => {
        mockStaged(
          stagedDetail({
            impact: impactWith({ task_id: impactTask }),
            steps: stillRunning
              ? { count: 1, edges: [{ node: applyStep("RUNNING") }] }
              : { count: 0, edges: [] },
          })
        );
        return { data: { SchemaChangeStagedApply: { ok: true, task: { id: "task-1" } } } };
      });
      vi.mocked(isTaskFinished).mockResolvedValue(true);
      vi.mocked(getTaskDetailsTitle).mockResolvedValue({
        id: "task-1",
        title: "Apply",
        state: "FAILED",
        available_actions: [],
      });
      const component = await render(<StagedSchemaPage />);
      await component.getByRole("button", { name: /Apply to the branch/ }).click();
      await component.getByRole("dialog").getByRole("button", { name: "Apply" }).click();
      await expect.element(component.getByText(/did not complete successfully/)).toBeVisible();
      await expect
        .element(component.getByRole("link", { name: "View task" }).last())
        .toHaveAttribute("href", "/tasks/task-1?branch=test-branch");
      const command = component.getByText("infrahub recover apply -- BRANCH");
      if (recovery) await expect.element(command).toBeVisible();
      else expect(command.query()).toBeNull();
    }
  );

  test.each([
    "immediately",
    "after a running step",
    "after leaving the page",
    "after the lookup clears",
  ])("refreshes the active schema when a staged revision is applied %s", async (timing) => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    vi.mocked(getSchemaHash).mockResolvedValue("old-hash");
    mockStaged(stagedDetail());
    const applied = generateDetailWire({ ...APPLIED_SUMMARY, id: STAGED_ID, branch: BRANCH });
    const finish = () => {
      vi.mocked(isTaskFinished).mockResolvedValue(true);
      vi.mocked(getSchemaHash).mockResolvedValue("new-hash");
      mockStaged(applied);
    };
    applyApiMock.mockImplementation(async () => {
      if (timing === "immediately") finish();
      else
        mockStaged(stagedDetail({ steps: { count: 1, edges: [{ node: applyStep("RUNNING") }] } }));
      return { data: { SchemaChangeStagedApply: { ok: true, task: { id: "task-1" } } } };
    });
    const component = await render(
      <QueryClientProvider client={client}>
        <ActiveSchemaHash />
        <StagedSchemaPage />
      </QueryClientProvider>
    );
    await expect.element(component.getByText("old-hash")).toBeVisible();

    await component.getByRole("button", { name: /Apply to the branch/ }).click();
    await component.getByRole("dialog").getByRole("button", { name: "Apply" }).click();
    if (timing !== "immediately") {
      await expect
        .element(summaryRows(component))
        .toMatchTextContent(/Applying the staged schema…/);
      expect(component.getByText(/infrahub recover apply/).query()).toBeNull();
      expect(getSchemaHash).toHaveBeenCalledTimes(1);
      if (timing === "after leaving the page") {
        await component.rerender(
          <QueryClientProvider client={client}>
            <ActiveSchemaHash />
          </QueryClientProvider>
        );
      }
      if (timing === "after the lookup clears") {
        client.setQueryData(schemaChangesQueryKeys.staged({ branchName: BRANCH }), null);
        await expect.element(component.getByText("No staged schema")).toBeVisible();
      }
      vi.mocked(isTaskFinished).mockRejectedValueOnce(new Error("Temporary failure"));
      const task = { queryKey: tasksQueryKeys.finished({ taskId: "task-1" }) };
      await client.refetchQueries(task);
      finish();
      await client.refetchQueries(task);
    }

    await expect.element(component.getByText("new-hash")).toBeVisible();
    if (timing !== "after leaving the page")
      await expect.element(component.getByText("No staged schema")).toBeVisible();
  });

  test("disables apply when an apply rolls back between detail reads", async () => {
    const client = new QueryClient();
    const ready = stagedDetail();
    mockStaged(ready);
    const component = await render(
      <QueryClientProvider client={client}>
        <StagedSchemaPage />
      </QueryClientProvider>
    );
    await expect.element(summaryRows(component)).toMatchTextContent(/Ready to apply/);

    await component.getByRole("button", { name: /Apply to the branch/ }).click();
    await expect.element(component.getByRole("dialog")).toBeVisible();
    const failed = stagedDetail({
      steps: { count: 1, edges: [{ node: applyStep("ROLLED_BACK") }] },
    });
    mockStaged(failed);
    await client.refetchQueries({
      queryKey: schemaChangesQueryKeys.detail({ branchName: BRANCH, schemaChangeId: STAGED_ID }),
    });

    await expect.element(summaryRows(component)).toMatchTextContent(/Apply failed/);
    await expect.element(component.getByRole("dialog")).not.toBeInTheDocument();
    expect(applyApiMock).not.toHaveBeenCalled();
    await expect
      .element(component.getByRole("button", { name: "Apply again" }))
      .toHaveAttribute("aria-disabled", "true");
  });

  test("replaces a ready impact when submission fails after the server records a failure", async () => {
    mockStaged(stagedDetail());
    calculateApiMock.mockImplementation(async () => {
      mockStaged(stagedDetail({ impact: impactWith({ status: "FAILED", error: "No worker" }) }));
      throw new Error("Submission failed");
    });
    const component = await render(<StagedSchemaPage />);
    await expect.element(summaryRows(component)).toMatchTextContent("Ready to apply");

    await component.getByRole("button", { name: /Recalculate impact/ }).click();

    await expect
      .element(summaryRows(component))
      .toMatchTextContent("The impact could not be calculatedNo worker");
    await expect
      .element(component.getByRole("button", { name: /Apply to the branch/ }))
      .toHaveAttribute("aria-disabled", "true");
  });

  test("refreshes planned operations when recalculation completes between reads", async () => {
    mockStaged(stagedDetail());
    calculateApiMock.mockResolvedValue({
      data: { SchemaChangeStagedImpactCalculate: { ok: true, task: { id: "task-2" } } },
    });
    const component = await render(<StagedSchemaPage />);
    const groups = component.getByRole("list", { name: "Operations by effect" });
    await expect.element(groups).toMatchTextContent(/2 with no data change/);

    mockStaged(
      stagedDetail({
        impact: impactWith({ id: "impact-2", calculated_at: "2026-12-15T10:00:00Z" }),
      })
    );
    vi.mocked(getSchemaChangeOperationsFromApi).mockResolvedValueOnce(
      generateOperationsApiResult(STAGED_ID, [
        generateOperationWire({ position: 0 }),
        generateOperationWire({ position: 1 }),
      ])
    );
    vi.mocked(getSchemaChangeOperationsFromApi).mockResolvedValue(
      generateOperationsApiResult(STAGED_ID, [
        generateOperationWire({ position: 0 }, 1, ["PLANNED"]),
        generateOperationWire({
          position: 1,
          migrations: {
            count: 1,
            edges: [
              {
                node: {
                  status: "PLANNED",
                  migration_name: "node.attribute.remove",
                  kind_counts: [{ kind: "DcimDevice", node_count: 40, deleted_count: 38 }],
                },
              },
            ],
          },
        }),
      ])
    );
    await component.getByRole("button", { name: /Recalculate impact/ }).click();

    await expect.element(groups).toMatchTextContent("1 would delete data");
  });

  test("sends one calculation when Recalculate impact is pressed again before the calculation shows", async () => {
    // GIVEN
    mockStaged(stagedDetail());
    calculateApiMock.mockResolvedValue({
      data: { SchemaChangeStagedImpactCalculate: { ok: true, task: { id: "task-2" } } },
    });
    const component = await render(<StagedSchemaPage />);
    const recalculate = component.getByRole("button", { name: /Recalculate impact/ });
    await recalculate.click();
    await expect.element(component.getByText("Recalculating the impact")).toBeVisible();

    // WHEN
    await recalculate.click({ force: true });

    // THEN
    await expect.element(recalculate).toHaveAttribute("aria-disabled", "true");
    expect(calculateApiMock).toHaveBeenCalledTimes(1);
    expect(calculateApiMock).toHaveBeenCalledWith({ branchName: BRANCH });
  });

  test("says what Discard deletes before the user confirms", async () => {
    // GIVEN
    mockStaged(stagedDetail());
    const component = await render(<StagedSchemaPage />);

    // WHEN
    await component.getByRole("button", { name: /Discard staged schema/ }).click();

    // THEN
    const dialog = component.getByRole("dialog");
    await expect.element(dialog).toMatchTextContent("Discard the staged schema?");
    await expect.element(dialog).toMatchTextContent("The staged schema and its 2 operations");
    await expect.element(dialog).toMatchTextContent(/The impact, calculated .+/);
    await expect
      .element(dialog)
      .toMatchTextContent(
        `The schema and data on ${BRANCH} stay unchanged. Keep your schema files if you want to stage them again.`
      );
  });

  test("omits the impact from the discard dialog before the first calculation", async () => {
    // GIVEN
    mockStaged(stagedDetail({ impact: null }));
    const component = await render(<StagedSchemaPage />);

    // WHEN
    await component.getByRole("button", { name: /Discard staged schema/ }).click();

    // THEN
    const dialog = component.getByRole("dialog");
    await expect.element(dialog).toMatchTextContent("The staged schema and its 2 operations");
    await expect.element(dialog).not.toMatchTextContent(/impact/i);
  });

  test("keeps the schema staged when the user keeps it", async () => {
    // GIVEN
    mockStaged(stagedDetail());
    const component = await render(<StagedSchemaPage />);
    await component.getByRole("button", { name: /Discard staged schema/ }).click();
    const dialog = component.getByRole("dialog");

    // WHEN
    await dialog.getByRole("button", { name: "Keep it staged" }).click();

    // THEN
    await expect.element(component.getByRole("dialog")).not.toBeInTheDocument();
    expect(discardApiMock).not.toHaveBeenCalled();
  });

  test("shows the empty page after discard without reading the deleted revision", async () => {
    mockStaged(stagedDetail());
    discardApiMock.mockImplementation(async () => {
      vi.mocked(getStagedSchemaChangeFromApi).mockResolvedValue({
        data: { InfrahubSchemaChange: { edges: [] } },
      });
      detailApiMock.mockClear();
      return { data: { SchemaChangeStagedDiscard: { ok: true } } };
    });
    const component = await render(<StagedSchemaPage />);

    // WHEN
    await component.getByRole("button", { name: /Discard staged schema/ }).click();
    await component
      .getByRole("dialog")
      .getByRole("button", { name: "Discard staged schema" })
      .click();

    // THEN
    await expect
      .poll(() => discardApiMock)
      .toHaveBeenCalledWith({ branchName: BRANCH, schemaChangeId: STAGED_ID });
    await expect.element(component.getByText("The staged schema was discarded")).toBeVisible();
    await expect.element(component.getByText("No staged schema")).toBeVisible();
    expect(detailApiMock).not.toHaveBeenCalled();
  });

  test("tells the user why the apply did not start", async () => {
    // GIVEN
    mockStaged(stagedDetail());
    applyApiMock.mockImplementation(async () => {
      mockStaged(stagedDetail({ id: "replacement", name: "replacement_schema" }));
      throw new Error("The branch stages another schema change");
    });
    const component = await render(<StagedSchemaPage />);

    // WHEN
    await component.getByRole("button", { name: /Apply to the branch/ }).click();
    await component.getByRole("dialog").getByRole("button", { name: "Apply" }).click();

    // THEN
    await expect.element(component.getByText("replacement_schema")).toBeVisible();
    await expect
      .element(
        component.getByText(
          "Could not apply the staged schema: The branch stages another schema change"
        )
      )
      .toBeVisible();
  });
});
