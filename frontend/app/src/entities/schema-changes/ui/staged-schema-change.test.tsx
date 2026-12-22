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
import { getMergeApplicationFromApi } from "@/entities/schema-changes/api/get-merge-application-from-api";
import { getSchemaChangeFromApi } from "@/entities/schema-changes/api/get-schema-change-from-api";
import { getSchemaChangeOperationsFromApi } from "@/entities/schema-changes/api/get-schema-change-operations-from-api";
import { getStagedApplyProgressFromApi } from "@/entities/schema-changes/api/get-schema-change-step-migrations-from-api";
import { getSchemaChangesFromApi } from "@/entities/schema-changes/api/get-schema-changes-from-api";
import { getStagedSchemaChangeFromApi } from "@/entities/schema-changes/api/get-staged-schema-change-from-api";

import { render } from "../../../../tests/components/render";
import { initPointerTracking } from "../../../../tests/components/utils";
import { generateBranch } from "../../../../tests/fake/branch";
import {
  generateDetailWire,
  generateImpactStepWire,
  generateImpactWire,
  generateOperationsApiResult,
  generateOperationWire,
  generateSchemaChangeApiResult,
  generateSchemaChangeMigration,
  generateSchemaChangesApiResult,
  generateStepMigrationsApiResult,
  generateStepWire,
  generateSummaryWire,
  generateValidationWire,
} from "../../../../tests/fake/schema-change";
import { schemaChangesQueryKeys } from "./queries/schema-change.query-keys";
import { SchemaMigrationsPage } from "./schema-migrations-page";

vi.mock("@/entities/schema/domain/use-cases/get-schema-hash");
vi.mock("@/entities/schema-changes/api/get-merge-application-from-api");
vi.mock("@/entities/schema-changes/api/get-staged-schema-change-from-api");
vi.mock("@/entities/authentication/ui/auth-provider");
vi.mock("@/entities/branches/ui/hooks/use-default-branch");
vi.mock("@/entities/branches/ui/hooks/use-branch-status");
vi.mock("@/entities/permission/domain/use-cases/has-global-permission");
vi.mock("@/entities/schema-changes/api/get-schema-changes-from-api");
vi.mock("@/entities/schema-changes/api/get-schema-change-from-api");
vi.mock("@/entities/schema-changes/api/get-schema-change-operations-from-api");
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
    impact: generateImpactWire({
      steps: {
        count: 1,
        edges: [{ node: generateImpactStepWire({ migrations: PLANNED_MIGRATIONS }) }],
      },
    }),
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

const WOULD_FAIL_IMPACT = impactWith({
  steps: {
    count: 1,
    edges: [
      {
        node: generateImpactStepWire({
          status: "WOULD_FAIL",
          migrations: PLANNED_MIGRATIONS,
          validations: { count: 1, edges: [{ node: FAILED_VALIDATION }] },
        }),
      },
    ],
  },
});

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

function mockStagedSummary(detail: DetailWire) {
  vi.mocked(getStagedSchemaChangeFromApi).mockResolvedValue({
    data: { InfrahubSchemaChange: { edges: [{ node: detail }] } },
  });
}

function mockStaged(detail: DetailWire) {
  vi.mocked(getSchemaChangesFromApi).mockImplementation(async ({ scope }) =>
    generateSchemaChangesApiResult(
      scope === "MERGE" ? [APPLIED_SUMMARY] : [STAGED_SUMMARY, APPLIED_SUMMARY]
    )
  );
  detailApiMock.mockImplementation(async ({ schemaChangeId }) =>
    generateSchemaChangeApiResult(
      schemaChangeId === STAGED_ID
        ? detail
        : generateDetailWire({ ...APPLIED_SUMMARY, branch: BRANCH })
    )
  );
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
  beforeEach(() => {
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
    vi.mocked(hasGlobalPermission).mockResolvedValue(true);
  });

  afterEach(() => {
    vi.resetAllMocks();
    window.history.replaceState(null, "", window.location.pathname);
  });

  test("shows the staged schema change first, with the revision it would become and the one it follows", async () => {
    // GIVEN
    mockStaged(stagedDetail());

    // WHEN
    const component = await render(<SchemaMigrationsPage />);

    // THEN
    const history = component.getByRole("complementary", { name: `Schema changes of ${BRANCH}` });
    await expect.element(history.getByRole("button").first()).toMatchTextContent(/^Staged/);
    await expect
      .element(component.getByRole("article").getByText("Staged", { exact: true }))
      .toBeVisible();
    await expect.element(component.getByText("Becomes 00004 if applied now")).toBeVisible();
    await expect.element(component.getByRole("link", { name: "00003" })).toBeVisible();
  });

  test.each<[string, Partial<DetailWire>, RegExp]>([
    ["ready", {}, /Ready to applyEvery object meets the staged schema\./],
    [
      "would fail",
      { impact: WOULD_FAIL_IMPACT },
      /Applying would fail1 operation would make 1 validation fail\..*View the failing objects/,
    ],
    [
      "waiting",
      { impact: impactWith({ status: "WAITING" }) },
      /Waiting for a worker to calculate the impact…/,
    ],
    [
      "calculating",
      { impact: impactWith({ status: "RUNNING" }) },
      /Calculating the impact…Nothing changes until it ends\./,
    ],
    [
      "calculating, with what the calculation is doing",
      { impact: impactWith({ status: "RUNNING", stage: "Counting the migrations" }) },
      /Calculating the impact… · Counting the migrationsNothing changes until it ends/,
    ],
    [
      "impact failed",
      { impact: impactWith({ status: "FAILED", error: "The calculation ran out of memory" }) },
      /The impact could not be calculatedThe calculation ran out of memory.*View the task log/,
    ],
    [
      "out of date",
      { impact: impactWith({ out_of_date: true }) },
      /The impact is out of dateThe schema of test-branch changed since\. Recalculate to view the current impact\./,
    ],
    [
      "invalid",
      {
        impact: impactWith({
          invalid_operations: [{ position: 1, reason: "ELEMENT_REMOVED", current_value: null }],
        }),
      },
      /The staged schema is invalid1 operation no longer fit\. Stage the file again or discard it\..*View the operations that no longer fit/,
    ],
    [
      "applying",
      { steps: { count: 1, edges: [{ node: applyStep("RUNNING") }] } },
      /Running: ApplyThe schema changes when the last migration ends\.1 of 3 migrations done/,
    ],
    [
      "apply failed",
      {
        steps: {
          count: 1,
          edges: [{ node: applyStep("ROLLED_BACK", "The pool LocationRack has no number left") }],
        },
      },
      /Apply failedRolled back\. The schema stays staged\.View the failed step/,
    ],
  ])("says where it stands when it is %s", async (_, overrides, expected) => {
    // GIVEN
    mockStaged(stagedDetail(overrides));

    // WHEN
    const component = await render(<SchemaMigrationsPage />);

    // THEN
    await expect
      .element(summaryRows(component).getByRole("listitem").first())
      .toMatchTextContent(expected);
  });

  test.each<[string, Partial<DetailWire>, string]>([
    ["would fail", { impact: WOULD_FAIL_IMPACT }, "Applying would fail"],
    ["out of date", { impact: impactWith({ out_of_date: true }) }, "The impact is out of date"],
    ["ready", {}, "Ready to apply"],
  ])(
    "marks the staged row of the history and says it is %s under its title",
    async (_, overrides, title) => {
      // GIVEN
      const detail = stagedDetail(overrides);
      mockStaged(detail);
      mockStagedSummary(detail);
      // WHEN
      const component = await render(<SchemaMigrationsPage />);

      // THEN
      const history = component.getByRole("complementary", { name: `Schema changes of ${BRANCH}` });
      const stagedRow = history.getByRole("button").first();
      await expect.element(stagedRow).toMatchTextContent(new RegExp(`^Staged.*${title}$`));
      await expect.element(stagedRow).toHaveAttribute("aria-current", "true");
      await expect.element(history.getByRole("button").nth(1)).not.toMatchTextContent(/Staged/);
    }
  );

  test("says on which data the impact was calculated, what changed since, and what applying would do", async () => {
    // GIVEN
    mockStaged(stagedDetail({ impact: { ...WOULD_FAIL_IMPACT, data_changed: true } }));

    // WHEN
    const component = await render(<SchemaMigrationsPage />);

    // THEN
    const rows = summaryRows(component);
    await expect.element(rows).toMatchTextContent(/Impact calculated on test-branch · .*/);
    await expect.element(rows).toMatchTextContent("Objects changed since this calculation");
    await expect
      .element(rows)
      .toMatchTextContent(
        "Applying would make 1 validation fail, delete 38 values and change 52 objects"
      );
    await expect.element(rows).toMatchTextContent("2 operations · 2 migrations");
  });

  test("links a failed calculation to the log of its task", async () => {
    // GIVEN
    mockStaged(stagedDetail({ impact: impactWith({ status: "FAILED", error: "Out of memory" }) }));

    // WHEN
    const component = await render(<SchemaMigrationsPage />);

    // THEN
    await expect
      .element(component.getByRole("link", { name: "View the task log" }))
      .toHaveAttribute("href", expect.stringMatching(/\/tasks\/task-1$/));
  });

  test("asks to recalculate when Infrahub could not check whether data changed", async () => {
    // GIVEN
    mockStaged(stagedDetail({ impact: impactWith({ data_changed: null }) }));
    calculateApiMock.mockResolvedValue({
      data: { SchemaChangeStagedImpactCalculate: { ok: true, task: { id: "task-2" } } },
    });

    // WHEN
    const component = await render(<SchemaMigrationsPage />);
    const rows = summaryRows(component);
    await expect
      .element(rows)
      .toMatchTextContent(
        "Infrahub couldn't check whether data changed since the calculation. Recalculate the impact to be sure."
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
    const component = await render(<SchemaMigrationsPage />);

    // THEN
    await expect
      .element(component.getByRole("button", { name: /Remove the attribute legacy_code/ }))
      .toHaveAccessibleName(new RegExp(`${expected}$`));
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
    const component = await render(<SchemaMigrationsPage />);
    await expect
      .element(summaryRows(component))
      .toMatchTextContent("The data impact could not be fully counted.");
  });

  test("lists the operations that would fail first, with the words of what they would do", async () => {
    // GIVEN
    mockStaged(stagedDetail({ impact: WOULD_FAIL_IMPACT }));

    // WHEN
    const component = await render(<SchemaMigrationsPage />);

    // THEN
    await expect
      .element(component.getByRole("list", { name: "Operations by effect" }))
      .toMatchTextContent("1 would fail or no longer fit1 with no data change");
    const operations = component.getByRole("region", { name: "2 operations" });
    const sections = operations.getByRole("heading", { level: 3 });
    await expect.element(sections.nth(0)).toMatchTextContent("Would fail or no longer fits1");
    await expect.element(sections.nth(1)).toMatchTextContent("No data change1");
    await expect
      .element(operations.getByRole("button", { name: /Make shortname of LocationSite mandatory/ }))
      .toHaveAccessibleName(/1 validation would fail$/);
    await expect
      .element(component.getByRole("region", { name: "Validations of the impact" }))
      .toMatchTextContent(/par1/);
  });

  test("offers Apply, Recalculate impact and Discard staged schema when it is ready", async () => {
    // GIVEN
    mockStaged(stagedDetail());

    // WHEN
    const component = await render(<SchemaMigrationsPage />);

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
    const component = await render(<SchemaMigrationsPage />);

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
      "Fix the objects that would fail, then recalculate the impact.",
    ],
    [
      "is invalid",
      {
        impact: impactWith({
          invalid_operations: [{ position: 1, reason: "VALUE_CHANGED", current_value: "S/N" }],
        }),
      },
      "The staged schema is invalid: discard it, stage the schema file again, or recalculate once every operation fits.",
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
      const component = await render(<SchemaMigrationsPage />);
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
    const component = await render(<SchemaMigrationsPage />);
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
      `${BRANCH} is merged, so its staged schema can no longer be applied, recalculated or discarded.`,
    ],
  ])("keeps every action unavailable %s, and says why", async (_, arrange, reason) => {
    // GIVEN
    arrange();
    mockStaged(stagedDetail());
    const component = await render(<SchemaMigrationsPage />);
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

  test("applies the reviewed staged schema change once the user confirms", async () => {
    // GIVEN
    mockStaged(stagedDetail());
    applyApiMock.mockResolvedValue({
      data: { SchemaChangeStagedApply: { ok: true, task: { id: "task-1" } } },
    });
    const component = await render(<SchemaMigrationsPage />);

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

  test.each(["immediately", "after a running step"])(
    "refreshes the active schema when a staged revision is applied %s",
    async (timing) => {
      const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
      vi.mocked(getSchemaHash).mockResolvedValue("old-hash");
      mockStaged(stagedDetail());
      const applied = generateDetailWire({ ...APPLIED_SUMMARY, id: STAGED_ID, branch: BRANCH });
      const finish = () => {
        vi.mocked(getSchemaHash).mockResolvedValue("new-hash");
        mockStaged(applied);
      };
      applyApiMock.mockImplementation(async () => {
        if (timing === "immediately") finish();
        else
          mockStaged(
            stagedDetail({ steps: { count: 1, edges: [{ node: applyStep("RUNNING") }] } })
          );
        return { data: { SchemaChangeStagedApply: { ok: true, task: { id: "task-1" } } } };
      });
      const component = await render(
        <QueryClientProvider client={client}>
          <ActiveSchemaHash />
          <SchemaMigrationsPage />
        </QueryClientProvider>
      );
      await expect.element(component.getByText("old-hash")).toBeVisible();

      await component.getByRole("button", { name: /Apply to the branch/ }).click();
      await component.getByRole("dialog").getByRole("button", { name: "Apply" }).click();
      if (timing !== "immediately") {
        await expect.element(summaryRows(component)).toMatchTextContent(/Running: Apply/);
        expect(getSchemaHash).toHaveBeenCalledTimes(1);
        finish();
        await client.refetchQueries({
          queryKey: schemaChangesQueryKeys.detail({
            branchName: BRANCH,
            schemaChangeId: STAGED_ID,
          }),
        });
      }

      await expect.element(component.getByText("new-hash")).toBeVisible();
    }
  );

  test("updates the history row when an apply rolls back between detail reads", async () => {
    const client = new QueryClient();
    const ready = stagedDetail();
    mockStaged(ready);
    mockStagedSummary(ready);
    const component = await render(
      <QueryClientProvider client={client}>
        <SchemaMigrationsPage />
      </QueryClientProvider>
    );
    const history = component.getByRole("complementary");
    await expect.element(history).toMatchTextContent(/Ready to apply/);
    await expect.element(summaryRows(component)).toMatchTextContent(/Ready to apply/);

    const failed = stagedDetail({
      steps: { count: 1, edges: [{ node: applyStep("ROLLED_BACK") }] },
    });
    mockStaged(failed);
    mockStagedSummary(failed);
    await client.refetchQueries({
      queryKey: schemaChangesQueryKeys.detail({ branchName: BRANCH, schemaChangeId: STAGED_ID }),
    });

    await expect.element(summaryRows(component)).toMatchTextContent(/Apply failed/);
    await expect.element(history).toMatchTextContent(/Apply failed/);
  });

  test("replaces a ready impact when submission fails after the server records a failure", async () => {
    mockStaged(stagedDetail());
    calculateApiMock.mockImplementation(async () => {
      mockStaged(stagedDetail({ impact: impactWith({ status: "FAILED", error: "No worker" }) }));
      throw new Error("Submission failed");
    });
    const component = await render(<SchemaMigrationsPage />);
    await expect.element(summaryRows(component)).toMatchTextContent("Ready to apply");

    await component.getByRole("button", { name: /Recalculate impact/ }).click();

    await expect
      .element(summaryRows(component))
      .toMatchTextContent("The impact could not be calculatedNo worker");
    await expect
      .element(component.getByRole("button", { name: /Apply to the branch/ }))
      .toHaveAttribute("aria-disabled", "true");
  });

  test("sends one calculation when Recalculate impact is pressed again before the calculation shows", async () => {
    // GIVEN
    mockStaged(stagedDetail());
    calculateApiMock.mockResolvedValue({
      data: { SchemaChangeStagedImpactCalculate: { ok: true, task: { id: "task-2" } } },
    });
    const component = await render(<SchemaMigrationsPage />);
    const recalculate = component.getByRole("button", { name: /Recalculate impact/ });
    await recalculate.click();
    await expect.element(component.getByText("Calculating the impact again")).toBeVisible();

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
    const component = await render(<SchemaMigrationsPage />);

    // WHEN
    await component.getByRole("button", { name: /Discard staged schema/ }).click();

    // THEN
    const dialog = component.getByRole("dialog");
    await expect.element(dialog).toMatchTextContent("Discard the staged schema?");
    await expect.element(dialog).toMatchTextContent("the staged schema, with its 2 operations;");
    await expect.element(dialog).toMatchTextContent(/its impact, calculated .*\./);
    await expect
      .element(dialog)
      .toMatchTextContent(
        `The schema and data of ${BRANCH} do not change. To stage it again, send the schema file to POST /api/schema/stage.`
      );
  });

  test("keeps the schema staged when the user keeps it", async () => {
    // GIVEN
    mockStaged(stagedDetail());
    const component = await render(<SchemaMigrationsPage />);
    await component.getByRole("button", { name: /Discard staged schema/ }).click();
    const dialog = component.getByRole("dialog");

    // WHEN
    await dialog.getByRole("button", { name: "Keep it staged" }).click();

    // THEN
    await expect.element(component.getByRole("dialog")).not.toBeInTheDocument();
    expect(discardApiMock).not.toHaveBeenCalled();
  });

  test.each([
    ["opened by its link", `?schema_change=${STAGED_ID}`],
    ["selected as the newest", ""],
  ])(
    "discards the staged schema change %s once the user confirms, says so and shows the newest one left",
    async (_, search) => {
      // GIVEN
      window.history.replaceState(null, "", search || window.location.pathname);
      mockStaged(stagedDetail());
      discardApiMock.mockImplementation(async () => {
        vi.mocked(getSchemaChangesFromApi).mockResolvedValue(
          generateSchemaChangesApiResult([APPLIED_SUMMARY])
        );
        detailApiMock.mockImplementation(async ({ schemaChangeId }) =>
          schemaChangeId === STAGED_ID
            ? { data: { InfrahubSchemaChange: { edges: [] } } }
            : generateSchemaChangeApiResult(
                generateDetailWire({ ...APPLIED_SUMMARY, branch: BRANCH })
              )
        );
        return { data: { SchemaChangeStagedDiscard: { ok: true } } };
      });
      const component = await render(<SchemaMigrationsPage />);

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
      const history = component.getByRole("complementary", { name: `Schema changes of ${BRANCH}` });
      await expect.element(history.getByRole("button")).toHaveAttribute("aria-current", "true");
      await expect.element(history.getByRole("button")).not.toMatchTextContent(/Staged/);
      await expect
        .element(component.getByText("This branch has no schema change with this ID."))
        .not.toBeInTheDocument();
      expect(new URLSearchParams(window.location.search).get("schema_change")).toBeNull();
    }
  );

  test("tells the user why the apply did not start", async () => {
    // GIVEN
    mockStaged(stagedDetail());
    applyApiMock.mockRejectedValue(new Error("The branch stages another schema change"));
    const component = await render(<SchemaMigrationsPage />);

    // WHEN
    await component.getByRole("button", { name: /Apply to the branch/ }).click();
    await component.getByRole("dialog").getByRole("button", { name: "Apply" }).click();

    // THEN
    await expect
      .element(
        component.getByText(
          "Could not apply the staged schema: The branch stages another schema change"
        )
      )
      .toBeVisible();
  });
});
