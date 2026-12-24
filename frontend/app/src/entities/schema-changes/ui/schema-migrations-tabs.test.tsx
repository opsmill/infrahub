import { QueryClient } from "@tanstack/react-query";
import { Outlet, Route, Routes } from "react-router";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { Component as BranchSchemaMigrationsTab } from "@/pages/branches/branch-details/schema-migrations-tab";
import { Component as BranchSchemaTab } from "@/pages/branches/branch-details/schema-tab";
import { Component as ProposedChangeDetails } from "@/pages/proposed-changes/details";
import { Component as ProposedChangeSchemaMigrationsTab } from "@/pages/proposed-changes/proposed-change-details/schema-migrations";

import { store } from "@/shared/stores";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { getBranchActionState } from "@/entities/branches/domain/use-cases/get-branch-action-state";
import { BranchTabs } from "@/entities/branches/ui/branch-tabs";
import { useDefaultBranch } from "@/entities/branches/ui/hooks/use-default-branch";
import type { BranchDetailsOutletContext } from "@/entities/branches/ui/routing/use-branch-details-outlet";
import { useGetArtifactsDiff } from "@/entities/diff/ui/queries/get-artifacts-diff.query";
import { useGetDiffSummary } from "@/entities/diff/ui/queries/get-diff-summary.query";
import { useGetFilesDiff } from "@/entities/diff/ui/queries/get-files-diff.query";
import { useGetValidatorsQuery } from "@/entities/diff/ui/queries/get-validators.query";
import { hasGlobalPermission } from "@/entities/permission/domain/use-cases/has-global-permission";
import type { ProposedChangeOutletContext } from "@/entities/proposed-changes/ui/routing/use-proposed-change-outlet";
import { ProposedChangeTabs } from "@/entities/proposed-changes/ui/tabs/proposed-change-tabs";
import { nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";
import { getBeforeMergeResultFromApi } from "@/entities/schema-changes/api/get-before-merge-result-from-api";
import { getFailedSchemaLoadsFromApi } from "@/entities/schema-changes/api/get-failed-schema-loads-from-api";
import { getMergeApplicationFromApi } from "@/entities/schema-changes/api/get-merge-application-from-api";
import { getSchemaChangeFromApi } from "@/entities/schema-changes/api/get-schema-change-from-api";
import { getSchemaChangeOperationCountsFromApi } from "@/entities/schema-changes/api/get-schema-change-operation-counts-from-api";
import { getSchemaChangeOperationsFromApi } from "@/entities/schema-changes/api/get-schema-change-operations-from-api";
import { getSchemaChangesFromApi } from "@/entities/schema-changes/api/get-schema-changes-from-api";
import { getStagedSchemaChangeFromApi } from "@/entities/schema-changes/api/get-staged-schema-change-from-api";
import { useGetTaskCount } from "@/entities/tasks/ui/queries/get-task-count.query";

import { render } from "../../../../tests/components/render";
import {
  generateBeforeMergeResultApiResult,
  generateBeforeMergeResultWire,
  generateWouldFailStepWire,
} from "../../../../tests/fake/before-merge-result";
import { generateBranch } from "../../../../tests/fake/branch";
import { generateProposedChange } from "../../../../tests/fake/proposed-change";
import { generateNodeSchema } from "../../../../tests/fake/schema";
import {
  generateDetailWire,
  generateOperationsApiResult,
  generateOperationWire,
  generateSchemaChangeApiResult,
  generateSchemaChangesApiResult,
  generateSummaryWire,
} from "../../../../tests/fake/schema-change";
import { getLoadedSchemaChanges } from "../domain/rules/schema-change-history";
import { getSchemaChangesQueryOptions } from "./queries/get-schema-changes.query";
import { SCHEMA_CHANGES_PAGE_SIZE } from "./queries/schema-changes.constants";

vi.mock("@/entities/branches/domain/use-cases/get-branch-action-state");
vi.mock("@/entities/permission/domain/use-cases/has-global-permission");
vi.mock("@/entities/schema-changes/api/get-schema-change-operation-counts-from-api");
vi.mock("@/entities/schema-changes/api/get-merge-application-from-api");
vi.mock("@/entities/schema-changes/api/get-staged-schema-change-from-api");
vi.mock("@/entities/authentication/ui/auth-provider");
vi.mock("@/entities/schema-changes/api/get-before-merge-result-from-api");
vi.mock("@/entities/proposed-changes/domain/use-cases/get-proposed-change-details", () => ({
  getProposedChangeDetails: async () => ({
    proposedChangeData: generateProposedChange({
      id: "pc-1",
      source_branch: { value: SOURCE_BRANCH },
      destination_branch: { value: "main" },
    }),
    metadata: { created_at: null, created_by: null, updated_at: null, updated_by: null },
  }),
}));
vi.mock("@/shared/components/buttons/retry", () => ({
  Retry: ({ onClick }: { onClick: () => void }) => (
    <button type="button" onClick={onClick}>
      Reload
    </button>
  ),
}));
vi.mock("@/entities/branches/ui/hooks/use-default-branch");
vi.mock("@/entities/schema-changes/api/get-failed-schema-loads-from-api");
vi.mock("@/entities/schema-changes/api/get-schema-changes-from-api");
vi.mock("@/entities/schema-changes/api/get-schema-change-from-api");
vi.mock("@/entities/schema-changes/api/get-schema-change-operations-from-api");
vi.mock("@/entities/diff/ui/node-diff", () => ({
  NodeDiff: ({ branch }: { branch?: string }) => <p>Schema diff of {branch}</p>,
}));
vi.mock("@/entities/diff/ui/queries/get-diff-summary.query");
vi.mock("@/entities/diff/ui/queries/get-files-diff.query");
vi.mock("@/entities/diff/ui/queries/get-artifacts-diff.query");
vi.mock(import("@/entities/diff/ui/queries/get-validators.query"), async (importOriginal) => ({
  ...(await importOriginal()),
  useGetValidatorsQuery: vi.fn(),
}));
vi.mock("@/entities/tasks/ui/queries/get-task-count.query");

const listApiMock = vi.mocked(getSchemaChangesFromApi);
const detailApiMock = vi.mocked(getSchemaChangeFromApi);

const SOURCE_BRANCH = "add-serial";

const NEWEST = generateSummaryWire({
  id: "change-2",
  name: "00002_locationsite_shortname_update",
  version: 2,
});
const OLDEST = generateSummaryWire({
  id: "change-1",
  name: "00001_infradevice_add",
  version: 1,
  operations: {
    count: 1,
    edges: [
      {
        node: generateOperationWire({
          operation_type: "NODE_ADD",
          kind: "InfraDevice",
          node_type: "NODE",
          section: null,
          element_name: null,
          property_name: null,
        }),
      },
    ],
  },
});
const NEWEST_TITLE = "Make shortname of LocationSite mandatory";
const STAGED = generateSummaryWire({
  id: "staged-1",
  name: "locationsite_shortname_update",
  status: "STAGED",
  version: null,
  applied_at: null,
});

function mockHistory() {
  listApiMock.mockResolvedValue(generateSchemaChangesApiResult([NEWEST, OLDEST]));
  detailApiMock.mockImplementation(async ({ schemaChangeId }) => {
    const summary = [STAGED, NEWEST, OLDEST].find(({ id }) => id === schemaChangeId);
    return generateSchemaChangeApiResult(
      summary ? generateDetailWire({ ...summary, branch: SOURCE_BRANCH }) : null
    );
  });
  vi.mocked(getSchemaChangeOperationsFromApi).mockImplementation(async ({ schemaChangeId }) =>
    generateOperationsApiResult(schemaChangeId, [])
  );
}

function mockPendingCounts() {
  const pending = { isPending: true, data: undefined, error: null };
  vi.mocked(useGetDiffSummary).mockReturnValue(
    pending as unknown as ReturnType<typeof useGetDiffSummary>
  );
  vi.mocked(useGetFilesDiff).mockReturnValue(
    pending as unknown as ReturnType<typeof useGetFilesDiff>
  );
  vi.mocked(useGetArtifactsDiff).mockReturnValue(
    pending as unknown as ReturnType<typeof useGetArtifactsDiff>
  );
  vi.mocked(useGetValidatorsQuery).mockReturnValue(
    pending as unknown as ReturnType<typeof useGetValidatorsQuery>
  );
  vi.mocked(useGetTaskCount).mockReturnValue(
    pending as unknown as ReturnType<typeof useGetTaskCount>
  );
}

function BranchDetailsLayout() {
  const branch = generateBranch({ name: SOURCE_BRANCH, is_default: false });
  return (
    <>
      <BranchTabs />
      <Outlet context={{ branch } satisfies BranchDetailsOutletContext} />
    </>
  );
}

function renderBranchDetails(path: string) {
  window.history.replaceState(null, "", path);
  return render(
    <Routes>
      <Route path="/branches/:branchName" element={<BranchDetailsLayout />}>
        <Route path="schema" element={<BranchSchemaTab />} />
        <Route path="schema-migrations" element={<BranchSchemaMigrationsTab />} />
      </Route>
    </Routes>
  );
}

function ProposedChangeLayout() {
  return (
    <>
      <ProposedChangeTabs showSchemaCheck sourceBranch={SOURCE_BRANCH} proposedChangeId="pc-1" />
      <Outlet
        context={
          {
            proposedChangeData: { id: "pc-1" },
            metadata: undefined,
            sourceBranch: SOURCE_BRANCH,
            destinationBranch: "main",
          } as unknown as ProposedChangeOutletContext
        }
      />
    </>
  );
}

function renderProposedChange(path: string) {
  window.history.replaceState(null, "", path);
  return render(
    <Routes>
      <Route path="/proposed-changes/:proposedChangeId" element={<ProposedChangeLayout />}>
        <Route path="schema-migrations" element={<ProposedChangeSchemaMigrationsTab />} />
      </Route>
    </Routes>
  );
}

async function getTabNames(component: Awaited<ReturnType<typeof render>>) {
  const tabs = component.getByRole("navigation", { name: "Tabs" }).getByRole("link").all();
  return tabs.map((tab) => tab.element().textContent);
}

describe("Schema Migrations tab", () => {
  const initialPath = window.location.pathname;

  beforeEach(() => {
    vi.resetAllMocks();
    vi.mocked(getFailedSchemaLoadsFromApi).mockResolvedValue({
      data: { InfrahubSchemaChange: { count: 0, edges: [] } },
    });
    vi.mocked(getBranchActionState).mockResolvedValue({ ongoingTaskCount: 0 });
    vi.mocked(hasGlobalPermission).mockResolvedValue(true);
    vi.mocked(getSchemaChangeOperationCountsFromApi).mockResolvedValue({
      data: { InfrahubSchemaChange: { edges: [] } },
    });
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
    mockHistory();
    mockPendingCounts();
  });

  afterEach(() => {
    window.history.replaceState(null, "", initialPath);
  });

  test("keeps the paginated branch history when switching to merge history and back", async () => {
    const client = new QueryClient();
    const applied = Array.from({ length: SCHEMA_CHANGES_PAGE_SIZE }, (_, index) =>
      generateSummaryWire({ id: `applied-${index}` })
    );
    const running = generateSummaryWire({
      id: "running",
      status: "RUNNING",
      version: null,
      applied_at: null,
    });
    listApiMock.mockImplementation(async ({ scope, limit, offset }) => {
      const rows = scope === "BRANCH" ? [running, ...applied] : applied;
      const start = offset ?? 0;
      return generateSchemaChangesApiResult(
        rows.slice(start, start + (limit ?? rows.length)),
        rows.length
      );
    });
    const branch = getSchemaChangesQueryOptions({ branchName: SOURCE_BRANCH, scope: "BRANCH" });
    const merge = getSchemaChangesQueryOptions({ branchName: SOURCE_BRANCH, scope: "MERGE" });
    const branchData = await client.fetchInfiniteQuery({ ...branch, pages: 2 });
    const mergeData = await client.fetchInfiniteQuery({ ...merge, pages: 2 });
    const restored = await client.ensureInfiniteQueryData(branch);

    expect(branchData.pages).toHaveLength(2);
    expect(mergeData.pages).toHaveLength(1);
    expect(mergeData.pages[0]?.count).toBe(applied.length);
    expect(getLoadedSchemaChanges(mergeData.pages).map((change) => change.id)).toEqual(
      applied.map((change) => change.id)
    );
    expect(getLoadedSchemaChanges(restored.pages).map((change) => change.id)).toEqual([
      running.id,
      ...applied.map((change) => change.id),
    ]);
    expect(listApiMock.mock.calls.map(([{ scope, offset }]) => [scope, offset])).toEqual([
      ["BRANCH", 0],
      ["BRANCH", SCHEMA_CHANGES_PAGE_SIZE],
      ["MERGE", 0],
    ]);
    client.clear();
  });

  test("follows the Schema tab of a branch and lists the schema changes of that branch", async () => {
    // GIVEN
    const component = await renderBranchDetails(`/branches/${SOURCE_BRANCH}/schema`);

    // WHEN
    await component.getByRole("link", { name: "Schema Migrations" }).click();

    // THEN
    await expect.element(component.getByRole("heading", { name: NEWEST_TITLE })).toBeVisible();
    expect(await getTabNames(component)).toEqual([
      "Details",
      "Data",
      "Files",
      "Artifacts",
      "Schema",
      "Schema Migrations",
    ]);
    expect(window.location.pathname).toBe(`/branches/${SOURCE_BRANCH}/schema-migrations`);
    expect(listApiMock).toHaveBeenCalledWith(
      expect.objectContaining({ branchName: SOURCE_BRANCH })
    );
  });

  test("keeps the selected schema change in the URL of the branch tab", async () => {
    // GIVEN
    const component = await renderBranchDetails(`/branches/${SOURCE_BRANCH}/schema-migrations`);

    // WHEN
    await component
      .getByRole("complementary")
      .getByRole("button", { name: /Add the kind InfraDevice/ })
      .click();

    // THEN
    await expect
      .poll(() => new URLSearchParams(window.location.search).get("schema_change"))
      .toBe("change-1");
    expect(window.location.pathname).toBe(`/branches/${SOURCE_BRANCH}/schema-migrations`);
    expect(detailApiMock).toHaveBeenCalledWith(
      expect.objectContaining({ branchName: SOURCE_BRANCH, schemaChangeId: "change-1" })
    );
  });

  test("opens the schema change that the URL selects in the branch tab", async () => {
    // GIVEN
    const url = `/branches/${SOURCE_BRANCH}/schema-migrations?schema_change=change-1`;

    // WHEN
    const component = await renderBranchDetails(url);

    // THEN
    await expect
      .element(component.getByRole("heading", { name: "Add the kind InfraDevice" }))
      .toBeVisible();
  });

  test("opens a parent revision of the same branch in the branch tab", async () => {
    // GIVEN
    detailApiMock.mockImplementation(async ({ schemaChangeId }) =>
      generateSchemaChangeApiResult(
        schemaChangeId === "change-2"
          ? generateDetailWire({
              ...NEWEST,
              branch: SOURCE_BRANCH,
              parent: { id: "change-1", name: OLDEST.name, branch: SOURCE_BRANCH, version: 1 },
            })
          : generateDetailWire({ ...OLDEST, branch: SOURCE_BRANCH })
      )
    );
    const component = await renderBranchDetails(`/branches/${SOURCE_BRANCH}/schema-migrations`);

    // WHEN
    await component.getByRole("link", { name: "00001" }).click();

    // THEN
    await expect
      .element(component.getByRole("heading", { name: "Add the kind InfraDevice" }))
      .toBeVisible();
    expect(window.location.pathname).toBe(`/branches/${SOURCE_BRANCH}/schema-migrations`);
    expect(new URLSearchParams(window.location.search).get("schema_change")).toBe("change-1");
  });

  test("follows the Schema tab of a proposed change and counts the schema changes of its source branch", async () => {
    // GIVEN
    const url = "/proposed-changes/pc-1/schema-migrations";

    // WHEN
    const component = await renderProposedChange(url);

    // THEN
    await expect.element(component.getByRole("heading", { name: NEWEST_TITLE })).toBeVisible();
    const tabs = await getTabNames(component);
    const schemaIndex = tabs.findIndex(
      (name) => name?.startsWith("Schema") && !name.startsWith("Schema Migrations")
    );
    expect(tabs[schemaIndex + 1]).toBe("Schema Migrations2");
    await expect
      .element(component.getByRole("navigation", { name: "Newer and older schema changes" }))
      .toHaveTextContent("1 / 2");
    const history = component.getByRole("complementary");
    expect(history.getByRole("button").all()).toHaveLength(2);

    expect(listApiMock).toHaveBeenCalledWith(
      expect.objectContaining({ scope: "MERGE", branchName: SOURCE_BRANCH })
    );
    expect(listApiMock).not.toHaveBeenCalledWith(
      expect.objectContaining({ scope: "MERGE", branchName: "test-branch" })
    );
  });

  test("reloads the source branch history and completed verdict from the proposed change header", async ({
    onTestFinished,
  }) => {
    const schemas = store.get(nodeSchemasAtom);
    onTestFinished(() => {
      store.set(nodeSchemasAtom, schemas);
    });
    store.set(nodeSchemasAtom, [generateNodeSchema({ kind: "CoreProposedChange" })]);
    const result = vi.mocked(getBeforeMergeResultFromApi);
    result.mockResolvedValue(generateBeforeMergeResultApiResult(generateBeforeMergeResultWire()));
    window.history.replaceState(null, "", "/proposed-changes/pc-1/schema-migrations");
    const component = await render(
      <Routes>
        <Route path="/proposed-changes/:proposedChangeId" element={<ProposedChangeDetails />}>
          <Route path="schema-migrations" element={<ProposedChangeSchemaMigrationsTab />} />
        </Route>
      </Routes>
    );
    const check = component.getByRole("region", { name: "Merge into main" });
    await expect.element(check).toMatchTextContent("Merging into main passes");
    await expect.poll(() => getTabNames(component)).toContain("Schema Migrations2");

    listApiMock.mockResolvedValue(generateSchemaChangesApiResult([OLDEST]));
    result.mockResolvedValue(
      generateBeforeMergeResultApiResult(
        generateBeforeMergeResultWire({ id: "replacement" }, [generateWouldFailStepWire()])
      )
    );
    await component.getByRole("button", { name: "Reload" }).click();

    await expect.poll(() => getTabNames(component)).toContain("Schema Migrations1");
    await expect.element(check).toMatchTextContent("Merging into main would fail");
    await expect
      .element(component.getByRole("heading", { name: "Add the kind InfraDevice" }))
      .toBeVisible();
  });

  test("links a staged revision to the dedicated page from branch history", async () => {
    const component = await renderBranchDetails(
      `/branches/${SOURCE_BRANCH}/schema-migrations?schema_change=staged-1`
    );
    await expect
      .element(component.getByRole("link", { name: "Review the staged schema" }))
      .toHaveAttribute("href", `/staged-schema?branch=${SOURCE_BRANCH}`);
    await expect
      .element(component.getByRole("button", { name: /Apply to the branch/ }))
      .not.toBeInTheDocument();
    expect(component.getByRole("complementary").getByRole("button").elements()).toHaveLength(2);
  });

  test.each(["RUNNING", "FAILED"] as const)(
    "explains why a directly linked %s load is outside the proposed change",
    async (status) => {
      detailApiMock.mockResolvedValue(
        generateSchemaChangeApiResult(generateDetailWire({ id: "outside", status }))
      );
      const component = await renderProposedChange(
        "/proposed-changes/pc-1/schema-migrations?schema_change=outside"
      );
      expect(getFailedSchemaLoadsFromApi).not.toHaveBeenCalled();
      await expect
        .element(component.getByText(/Only applied schema revisions are eligible to merge/))
        .toBeVisible();
      await expect
        .element(component.getByRole("button", { name: "View the newest schema revision" }))
        .toBeVisible();
    }
  );

  test("does not show the staged schema change or its actions when a link selects it on a proposed change", async () => {
    // GIVEN

    // WHEN
    const component = await renderProposedChange(
      "/proposed-changes/pc-1/schema-migrations?schema_change=staged-1"
    );

    // THEN
    await expect.element(component.getByText(/This change is still staged/)).toBeVisible();
    await expect.element(component.getByRole("button", { name: /^Apply/ })).not.toBeInTheDocument();
    await expect
      .element(component.getByRole("button", { name: /^Discard/ }))
      .not.toBeInTheDocument();
  });

  test("leads from a staged schema change selected on a proposed change to the newest schema change", async () => {
    // GIVEN
    const component = await renderProposedChange(
      "/proposed-changes/pc-1/schema-migrations?schema_change=staged-1"
    );

    // WHEN
    await component.getByRole("button", { name: "View the newest schema revision" }).click();

    // THEN
    await expect.element(component.getByRole("heading", { name: NEWEST_TITLE })).toBeVisible();
  });

  test("does not count the schema changes of a proposed change for a visitor who is not logged in", async () => {
    // GIVEN
    vi.mocked(useAuth).mockReturnValue({
      accessToken: "",
      isAuthenticated: false,
      setToken: () => {},
      user: null,
    });

    // WHEN
    const component = await renderProposedChange("/proposed-changes/pc-1/schema-migrations");

    // THEN
    await expect
      .element(component.getByText("Log in to view the schema changes of a branch."))
      .toBeVisible();
    expect(await getTabNames(component)).toContain("Schema Migrations");
    expect(listApiMock).not.toHaveBeenCalled();
  });
});
