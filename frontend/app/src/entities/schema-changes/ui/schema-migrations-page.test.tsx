import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useSearchParams } from "react-router";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { userEvent } from "vitest/browser";

import { SchemaMigrationsPage } from "@/pages/schema-migrations/schema-migrations-page";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { getBranchActionState } from "@/entities/branches/domain/use-cases/get-branch-action-state";
import { BranchContext } from "@/entities/branches/ui/branches-provider";
import { useDefaultBranch } from "@/entities/branches/ui/hooks/use-default-branch";
import { hasGlobalPermission } from "@/entities/permission/domain/use-cases/has-global-permission";
import { getBeforeMergeResultFromApi } from "@/entities/schema-changes/api/get-before-merge-result-from-api";
import { getFailedSchemaLoadsFromApi } from "@/entities/schema-changes/api/get-failed-schema-loads-from-api";
import { getMergeApplicationFromApi } from "@/entities/schema-changes/api/get-merge-application-from-api";
import { getSchemaChangeFromApi } from "@/entities/schema-changes/api/get-schema-change-from-api";
import { getSchemaChangeOperationMigrationsFromApi } from "@/entities/schema-changes/api/get-schema-change-operation-migrations-from-api";
import { getSchemaChangeOperationsFromApi } from "@/entities/schema-changes/api/get-schema-change-operations-from-api";
import { getSchemaChangesFromApi } from "@/entities/schema-changes/api/get-schema-changes-from-api";
import { getStagedSchemaChangeFromApi } from "@/entities/schema-changes/api/get-staged-schema-change-from-api";
import { schemaChangesQueryKeys } from "@/entities/schema-changes/ui/queries/schema-change.query-keys";

import { render } from "../../../../tests/components/render";
import { generateBeforeMergeResultApiResult } from "../../../../tests/fake/before-merge-result";
import { generateBranch } from "../../../../tests/fake/branch";
import {
  generateDetailWire,
  generateOperationMigrationEdge,
  generateOperationMigrationsApiResult,
  generateOperationsApiResult,
  generateOperationWire,
  generateSchemaChangeApiResult,
  generateSchemaChangesApiResult,
  generateStepWire,
  generateSummaryWire,
} from "../../../../tests/fake/schema-change";

vi.mock("@/entities/permission/domain/use-cases/has-global-permission");
vi.mock("@/entities/branches/domain/use-cases/get-branch-action-state");
vi.mock("@/entities/schema-changes/api/get-merge-application-from-api");
vi.mock("@/entities/schema-changes/api/get-staged-schema-change-from-api");
vi.mock("@/entities/authentication/ui/auth-provider");
vi.mock("@/entities/branches/ui/hooks/use-default-branch");
vi.mock("@/entities/schema-changes/api/get-failed-schema-loads-from-api");
vi.mock("@/entities/schema-changes/api/get-schema-changes-from-api");
vi.mock("@/entities/schema-changes/api/get-before-merge-result-from-api");
vi.mock("@/entities/schema-changes/api/get-schema-change-from-api");
vi.mock("@/entities/schema-changes/api/get-schema-change-operations-from-api");
vi.mock("@/entities/schema-changes/api/get-schema-change-operation-migrations-from-api");

const listApiMock = vi.mocked(getSchemaChangesFromApi);
const detailApiMock = vi.mocked(getSchemaChangeFromApi);
const operationsApiMock = vi.mocked(getSchemaChangeOperationsFromApi);
const operationMigrationsApiMock = vi.mocked(getSchemaChangeOperationMigrationsFromApi);

const MIGRATION_COUNT = 12;

function mockAuthentication(isAuthenticated: boolean) {
  vi.mocked(useAuth).mockReturnValue({
    accessToken: isAuthenticated ? "token" : "",
    isAuthenticated,
    setToken: () => {},
    user: isAuthenticated ? { id: "user-1" } : null,
  });
}

const NEWEST = generateSummaryWire({
  id: "change-2",
  name: "00002_locationsite_shortname_update",
  version: 2,
});
const PREVIOUS = generateSummaryWire({
  id: "change-1",
  name: "00001_devicesite_rename",
  version: 1,
  operations: {
    count: 2,
    edges: [
      {
        node: {
          ...generateOperationWire({
            operation_type: "ELEMENT_ADD",
            kind: "DcimDevice",
            element_name: "serial",
            property_name: null,
          }),
        },
      },
    ],
  },
});

const OLDEST = generateSummaryWire({
  id: "change-0",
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

const HISTORY_PAGE_SIZE = 50;

// A read that takes a moment, so the page renders while it loads, as over a network.
const PAGE_READ_DELAY_MS = 50;

// Long enough for several reads of a page, had the history kept loading after a failure.
const HISTORY_RETRY_WAIT_MS = 500;

/** A history of three schema changes; with `isPaged`, the oldest comes on a second page. */
function mockThreeChanges({ isPaged = false }: { isPaged?: boolean } = {}) {
  mockHistory();
  listApiMock.mockImplementation(async ({ offset }) => {
    if (!isPaged) return generateSchemaChangesApiResult([NEWEST, PREVIOUS, OLDEST]);
    return offset === 0
      ? generateSchemaChangesApiResult([NEWEST, PREVIOUS], HISTORY_PAGE_SIZE + 1)
      : generateSchemaChangesApiResult([OLDEST], HISTORY_PAGE_SIZE + 1);
  });
  detailApiMock.mockImplementation(async ({ schemaChangeId }) => {
    const summary = [NEWEST, PREVIOUS, OLDEST].find(({ id }) => id === schemaChangeId);
    return generateSchemaChangeApiResult(summary ? generateDetailWire(summary) : null);
  });
}

function getPager(component: Awaited<ReturnType<typeof render>>) {
  const pager = component.getByRole("navigation", { name: "Newer and older schema changes" });
  return {
    pager,
    newer: pager.getByRole("button", { name: /^Newer/ }),
    older: pager.getByRole("button", { name: /^Older/ }),
  };
}

const NEWEST_TITLE = "Make shortname of LocationSite mandatory";
const PREVIOUS_TITLE = "Add the attribute serial to DcimDevice, and 1 more operation";
const OLDEST_TITLE = "Add the kind InfraDevice";

function mockHistory() {
  listApiMock.mockResolvedValue(generateSchemaChangesApiResult([NEWEST, PREVIOUS]));
  detailApiMock.mockImplementation(async ({ schemaChangeId }) =>
    generateSchemaChangeApiResult(
      schemaChangeId === "change-2"
        ? generateDetailWire({ ...NEWEST })
        : schemaChangeId === "change-1"
          ? generateDetailWire({ ...PREVIOUS, steps: { count: 0, edges: [] } })
          : null
    )
  );
  operationsApiMock.mockImplementation(async ({ schemaChangeId }) =>
    schemaChangeId === "change-2"
      ? generateOperationsApiResult("change-2", [
          generateOperationWire({}, MIGRATION_COUNT, Array(MIGRATION_COUNT).fill("APPLIED")),
        ])
      : generateOperationsApiResult("change-1", [])
  );
  operationMigrationsApiMock.mockImplementation(async ({ offset = 0, limit = 0 }) => {
    const edges = Array.from({ length: MIGRATION_COUNT }, (_, index) =>
      generateOperationMigrationEdge(
        {
          id: `migration-${index + 1}`,
          schema_kind: `LocationKind${index + 1}`,
          migration_name: "attribute.optional.update",
        },
        index === 0 ? "STATED" : "DERIVED"
      )
    ).slice(offset ?? 0, (offset ?? 0) + (limit ?? 0));
    return generateOperationMigrationsApiResult("change-2", 0, edges, MIGRATION_COUNT);
  });
}

describe("SchemaMigrationsPage", () => {
  beforeEach(() => {
    vi.resetAllMocks();
    vi.mocked(getFailedSchemaLoadsFromApi).mockResolvedValue({
      data: { InfrahubSchemaChange: { count: 0, edges: [] } },
    });
    vi.mocked(hasGlobalPermission).mockResolvedValue(true);
    vi.mocked(getBranchActionState).mockResolvedValue({ ongoingTaskCount: 0 });
    vi.mocked(getMergeApplicationFromApi).mockResolvedValue({
      data: { InfrahubSchemaChangeMergeApplication: null },
    });
    vi.mocked(getStagedSchemaChangeFromApi).mockResolvedValue({
      data: { InfrahubSchemaChange: { edges: [] } },
    });
    mockAuthentication(true);
    vi.mocked(useDefaultBranch).mockReturnValue(generateBranch({ name: "main", is_default: true }));
    vi.mocked(getBeforeMergeResultFromApi).mockResolvedValue(
      generateBeforeMergeResultApiResult(null)
    );
  });

  afterEach(() => {
    window.history.replaceState(null, "", window.location.pathname);
  });

  test("asks a visitor who is not logged in to log in, without reading the history", async () => {
    // GIVEN
    mockAuthentication(false);

    // WHEN
    const component = await render(<SchemaMigrationsPage />);

    // THEN
    await expect
      .element(component.getByText("Log in to view the schema changes of a branch."))
      .toBeVisible();
    expect(listApiMock).not.toHaveBeenCalled();
  });

  test("shows the empty state when the branch has no schema change", async () => {
    // GIVEN
    listApiMock.mockResolvedValue(generateSchemaChangesApiResult([]));

    // WHEN
    const component = await render(<SchemaMigrationsPage />);

    // THEN
    const header = component.getByRole("banner");
    await expect.element(header.getByRole("heading", { name: "Schema Migrations" })).toBeVisible();
    await expect
      .element(header)
      .toMatchTextContent(
        "Review schema revisions on test-branch, including operations and migrations."
      );
    await expect.element(component.getByText("No schema revisions on this branch")).toBeVisible();
    await expect
      .element(component.getByText("Changes to the schema of test-branch appear here."))
      .toBeVisible();
  });

  test("shows the error when the history cannot be read", async () => {
    // GIVEN
    listApiMock.mockRejectedValue(
      new Error("Authentication is required to perform this operation")
    );

    // WHEN
    const component = await render(<SchemaMigrationsPage />);

    // THEN
    await expect
      .element(
        component.getByText(
          "Could not load the schema changes: Authentication is required to perform this operation"
        )
      )
      .toBeVisible();
  });

  test("lists the schema changes, newest first, and opens the newest", async () => {
    // GIVEN
    mockHistory();

    // WHEN
    const component = await render(<SchemaMigrationsPage />);

    // THEN
    const history = component.getByRole("complementary", { name: "Schema changes of test-branch" });
    const rows = history.getByRole("button");
    await expect
      .element(rows.nth(0))
      .toHaveAccessibleName(/^00002 Make shortname of LocationSite mandatory /);
    await expect.element(rows.nth(0)).toHaveAttribute("aria-current", "true");
    await expect
      .element(rows.nth(1))
      .toHaveAccessibleName(/^00001 Add the attribute serial to DcimDevice, and 1 more operation /);
    await expect
      .element(component.getByRole("heading", { name: "Make shortname of LocationSite mandatory" }))
      .toBeVisible();
  });

  test("selects a schema change in the URL when its row is pressed", async () => {
    // GIVEN
    mockHistory();
    const component = await render(<SchemaMigrationsPage />);

    // WHEN
    await component
      .getByRole("complementary")
      .getByRole("button", { name: /Add the attribute serial to DcimDevice/ })
      .click();

    // THEN
    await expect
      .element(
        component.getByRole("heading", {
          name: "Add the attribute serial to DcimDevice, and 1 more operation",
        })
      )
      .toBeVisible();
    expect(new URLSearchParams(window.location.search).get("schema_change")).toBe("change-1");
  });

  test("shows the schema diff and the first page of migrations of an expanded operation", async () => {
    // GIVEN
    mockHistory();
    const component = await render(<SchemaMigrationsPage />);

    // WHEN
    await component.getByRole("button", { name: /LocationSite\.shortname/ }).click();

    // THEN
    const diff = component.getByRole("region", { name: "Schema diff" });
    await expect.element(diff.getByText("optional")).toBeVisible();
    await expect.element(diff.getByText("true")).toBeVisible();
    await expect.element(diff.getByText("false")).toBeVisible();
    await expect.element(component.getByText("LocationKind1.shortname.optional")).toBeVisible();
    await expect.element(component.getByRole("cell", { name: "Derived" }).first()).toBeVisible();
    await expect.element(component.getByText("LocationKind10.shortname.optional")).toBeVisible();
    await expect
      .element(component.getByText("LocationKind11.shortname.optional"))
      .not.toBeInTheDocument();
  });

  test("pages the migrations of an operation ten at a time", async () => {
    // GIVEN
    mockHistory();
    const component = await render(<SchemaMigrationsPage />);
    await component.getByRole("button", { name: /LocationSite\.shortname/ }).click();
    const pager = component.getByRole("navigation", {
      name: "Pages of the migrations of LocationSite.shortname",
    });

    // WHEN
    await pager.getByRole("button", { name: "Next" }).click();

    // THEN
    await expect.element(component.getByText("LocationKind11.shortname.optional")).toBeVisible();
    await expect.element(component.getByText("LocationKind12.shortname.optional")).toBeVisible();
    await expect.element(component.getByRole("cell", { name: "Derived" }).first()).toBeVisible();
    // The last page keeps the focus on Next, which says that it leads nowhere.
    const next = pager.getByRole("button", { name: "Next" });
    await expect.element(next).toHaveAttribute("aria-disabled", "true");
    await expect.element(next).toHaveFocus();
    await expect
      .element(component.getByText("LocationKind1.shortname.optional", { exact: true }))
      .not.toBeInTheDocument();
    expect(operationMigrationsApiMock).toHaveBeenLastCalledWith(
      expect.objectContaining({
        schemaChangeId: "change-2",
        operationOffset: 0,
        limit: 10,
        offset: 10,
      })
    );
  });

  test("shows the steps that applied the schema change, with the objects that fail a validation", async () => {
    // GIVEN
    window.history.replaceState(null, "", "?branch=branch-1");
    mockHistory();
    detailApiMock.mockResolvedValue(
      generateSchemaChangeApiResult(
        generateDetailWire({
          ...NEWEST,
          steps: {
            count: 1,
            edges: [
              {
                node: generateStepWire({
                  status: "FAILED",
                  error: "2 nodes have no shortname",
                  application: {
                    ...generateStepWire().application,
                    type: "MERGE",
                    status: "FAILED",
                    source_branch: "branch-1",
                    final_validations: {
                      count: 1,
                      edges: [
                        {
                          node: {
                            id: "validation-1",
                            constraint_name: "attribute.optional.update",
                            path: "schema/LocationSite/shortname/optional",
                            result: "FAILED",
                            causes: [],
                            error: null,
                            failing_nodes: {
                              count: 1,
                              hidden_count: 1,
                              total: 2,
                              edges: [
                                {
                                  node: {
                                    id: "site-1",
                                    kind: "LocationSite",
                                    display_label: "Paris",
                                    detail: null,
                                  },
                                },
                              ],
                            },
                          },
                        },
                      ],
                    },
                  },
                }),
              },
            ],
          },
        })
      )
    );

    // WHEN
    const component = await render(<SchemaMigrationsPage />);

    // THEN
    await expect.element(component.getByText("Merge of branch-1 into main")).toBeVisible();
    await expect.element(component.getByText("2 nodes have no shortname")).toBeVisible();
    await expect.element(component.getByText("2 failing objects")).toBeVisible();
    await expect.element(component.getByText("Paris", { exact: true })).toBeVisible();
    await expect.element(component.getByRole("link", { name: "Paris" })).not.toBeInTheDocument();
    await expect
      .element(
        component.getByText(
          "1 object not listed: you can't view their kind, they no longer exist, or their kind was removed from the schema"
        )
      )
      .toBeVisible();
  });

  test("opens the newest schema change of a branch after a switch to it from a selected one", async () => {
    // GIVEN
    mockHistory();
    const OTHER = generateSummaryWire({
      id: "change-other",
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
    listApiMock.mockImplementation(async ({ branchName }) =>
      generateSchemaChangesApiResult(branchName === "branch-b" ? [OTHER] : [NEWEST, PREVIOUS])
    );
    detailApiMock.mockImplementation(async ({ branchName, schemaChangeId }) => {
      if (branchName === "branch-b")
        return generateSchemaChangeApiResult(generateDetailWire(OTHER));
      return generateSchemaChangeApiResult(
        schemaChangeId === "change-2"
          ? generateDetailWire(NEWEST)
          : generateDetailWire({ ...PREVIOUS, steps: { count: 0, edges: [] } })
      );
    });
    function PageOnBranch({ branchName }: { branchName: string }) {
      return (
        <BranchContext
          value={{
            currentBranch: generateBranch({ name: branchName }),
            setCurrentBranch: () => {},
          }}
        >
          <SchemaMigrationsPage />
        </BranchContext>
      );
    }
    const component = await render(<PageOnBranch branchName="branch-a" />);
    await component
      .getByRole("complementary")
      .getByRole("button", { name: /Add the attribute serial to DcimDevice/ })
      .click();
    await expect
      .poll(() => new URLSearchParams(window.location.search).get("schema_change"))
      .toBe("change-1");

    // WHEN
    await component.rerender(<PageOnBranch branchName="branch-b" />);

    // THEN
    await expect
      .element(component.getByRole("heading", { name: "Add the kind InfraDevice" }))
      .toBeVisible();
    await expect
      .poll(() => new URLSearchParams(window.location.search).get("schema_change"))
      .toBeNull();
  });

  test("opens the parent revision of another branch on that branch", async () => {
    // GIVEN
    window.history.replaceState(null, "", "?branch=branch-a");
    mockHistory();
    listApiMock.mockImplementation(async ({ branchName }) =>
      generateSchemaChangesApiResult(branchName === "branch-b" ? [OLDEST] : [NEWEST, PREVIOUS])
    );
    detailApiMock.mockImplementation(async ({ branchName, schemaChangeId }) => {
      if (branchName === "branch-b") {
        return generateSchemaChangeApiResult(
          schemaChangeId === "change-0"
            ? generateDetailWire({ ...OLDEST, branch: "branch-b" })
            : null
        );
      }
      return generateSchemaChangeApiResult(
        generateDetailWire({
          ...NEWEST,
          branch: "branch-a",
          parent: { id: "change-0", name: "00001_infradevice_add", branch: "branch-b", version: 1 },
        })
      );
    });
    // The app reads the current branch from the URL.
    function PageOnUrlBranch() {
      const [searchParams] = useSearchParams();
      return (
        <BranchContext
          value={{
            currentBranch: generateBranch({ name: searchParams.get("branch") ?? "main" }),
            setCurrentBranch: () => {},
          }}
        >
          <SchemaMigrationsPage />
        </BranchContext>
      );
    }
    const component = await render(<PageOnUrlBranch />);

    // WHEN
    await component.getByRole("link", { name: "00001" }).click();

    // THEN
    await expect.element(component.getByRole("heading", { name: OLDEST_TITLE })).toBeVisible();
    await expect
      .poll(() => new URLSearchParams(window.location.search).get("schema_change"))
      .toBe("change-0");
    expect(new URLSearchParams(window.location.search).get("branch")).toBe("branch-b");
  });

  test("offers the newest schema change when the branch has none with the selected ID", async () => {
    // GIVEN
    window.history.replaceState(null, "", "?schema_change=change-gone");
    mockHistory();
    const component = await render(<SchemaMigrationsPage />);
    await expect
      .element(component.getByText("This branch has no schema change with this ID."))
      .toBeVisible();

    // WHEN
    await component.getByRole("button", { name: "View the newest schema revision" }).click();

    // THEN
    await expect
      .element(component.getByRole("heading", { name: "Make shortname of LocationSite mandatory" }))
      .toBeVisible();
    await expect
      .poll(() => new URLSearchParams(window.location.search).get("schema_change"))
      .toBeNull();
  });

  test("links a failing object to the branch whose data the load validated", async () => {
    // GIVEN
    mockHistory();
    detailApiMock.mockResolvedValue(
      generateSchemaChangeApiResult(
        generateDetailWire({
          ...NEWEST,
          steps: {
            count: 1,
            edges: [
              {
                node: generateStepWire({
                  status: "FAILED",
                  application: {
                    ...generateStepWire().application,
                    branch: "branch-1",
                    status: "FAILED",
                  },
                  validations: {
                    count: 1,
                    edges: [
                      {
                        node: {
                          id: "validation-1",
                          constraint_name: "attribute.optional.update",
                          path: "schema/LocationSite/shortname/optional",
                          result: "FAILED",
                          causes: [],
                          error: null,
                          failing_nodes: {
                            count: 1,
                            hidden_count: 0,
                            total: 1,
                            edges: [
                              {
                                node: {
                                  id: "site-1",
                                  kind: "LocationSite",
                                  display_label: "Paris",
                                  detail: null,
                                },
                              },
                            ],
                          },
                        },
                      },
                    ],
                  },
                }),
              },
            ],
          },
        })
      )
    );

    // WHEN
    const component = await render(<SchemaMigrationsPage />);

    // THEN
    const link = component.getByRole("link", { name: "Paris" });
    await expect.element(link).toBeVisible();
    const href = link.element().getAttribute("href");
    expect(new URL(href ?? "", window.location.origin).searchParams.get("branch")).toBe("branch-1");
  });

  test("summarizes the selected schema change: its revision, its result, the data it ran on and its operations", async () => {
    // GIVEN
    mockHistory();

    // WHEN
    const component = await render(<SchemaMigrationsPage />);

    // THEN
    const summary = component.getByRole("region", {
      name: "Make shortname of LocationSite mandatory",
    });
    await expect.element(summary.getByText("Revision 00002")).toBeVisible();
    await expect.element(summary.getByText("00002_locationsite_shortname_update")).toBeVisible();
    await expect
      .element(summary.getByRole("button", { name: "Copy the schema change name" }))
      .toBeVisible();
    const result = summary.getByRole("list", { name: "Result of the schema change" });
    await expect.element(result).toMatchTextContent("Applied to main on Dec 1, 2026");
    await expect.element(result).toMatchTextContent("Ran on the data of main in 1 load");
    await expect.element(result).toMatchTextContent("1 operation · 0 migrations");
    await expect
      .element(summary.getByRole("list", { name: "Operations by effect" }))
      .toHaveTextContent("1 with migrations for other changes");
  });

  test("moves to the group of operations that a count of the summary names", async () => {
    // GIVEN
    mockHistory();
    const component = await render(<SchemaMigrationsPage />);

    // WHEN
    await component.getByRole("link", { name: "1 with migrations for other changes" }).click();

    // THEN
    await expect
      .poll(() => document.activeElement?.id)
      .toBe("schema-change-operations-CHANGED_DATA");
  });

  test("shows the error of a failed schema change with the step that failed, and moves to its failing objects", async () => {
    // GIVEN
    window.history.replaceState(null, "", "?branch=branch-1");
    mockHistory();
    detailApiMock.mockResolvedValue(
      generateSchemaChangeApiResult(
        generateDetailWire({
          ...NEWEST,
          status: "FAILED",
          steps: {
            count: 1,
            edges: [
              {
                node: generateStepWire({
                  id: "step-merge",
                  status: "FAILED",
                  error: "2 nodes have no shortname",
                  application: {
                    ...generateStepWire().application,
                    type: "MERGE",
                    status: "FAILED",
                    source_branch: "branch-1",
                    final_validations: {
                      count: 1,
                      edges: [
                        {
                          node: {
                            id: "validation-1",
                            constraint_name: "attribute.optional.update",
                            path: "schema/LocationSite/shortname/optional",
                            result: "FAILED",
                            causes: [],
                            error: null,
                            failing_nodes: { count: 0, hidden_count: 2, total: 2, edges: [] },
                          },
                        },
                      ],
                    },
                  },
                }),
              },
            ],
          },
        })
      )
    );
    const component = await render(<SchemaMigrationsPage />);
    const result = component.getByRole("list", { name: "Result of the schema change" });
    await expect.element(result).toMatchTextContent("Merge of branch-1 into main failed");
    await expect.element(result).toMatchTextContent("2 nodes have no shortname");

    // WHEN
    await result.getByRole("link", { name: "View the failing objects" }).click();

    // THEN
    await expect.poll(() => document.activeElement?.id).toBe("schema-change-step-step-merge");
    await expect
      .element(
        component.getByText(
          "2 objects not listed: you can't view their kind, they no longer exist, or their kind was removed from the schema"
        )
      )
      .toBeVisible();
  });

  test("opens the parent revision of the same branch from its link, and offers no other button to it", async () => {
    // GIVEN
    mockHistory();
    detailApiMock.mockImplementation(async ({ schemaChangeId }) =>
      generateSchemaChangeApiResult(
        schemaChangeId === "change-2"
          ? generateDetailWire({
              ...NEWEST,
              parent: {
                id: "change-1",
                name: "00001_devicesite_rename",
                branch: "main",
                version: 1,
              },
            })
          : generateDetailWire({ ...PREVIOUS, steps: { count: 0, edges: [] } })
      )
    );
    const component = await render(<SchemaMigrationsPage />);
    await expect.element(component.getByText("Follows schema revision 00001")).toBeVisible();
    await expect
      .element(component.getByRole("button", { name: /View the parent revision/ }))
      .not.toBeInTheDocument();

    // WHEN
    await component.getByRole("link", { name: "00001" }).click();

    // THEN
    await expect
      .element(
        component.getByRole("heading", {
          name: "Add the attribute serial to DcimDevice, and 1 more operation",
        })
      )
      .toBeVisible();
    expect(new URLSearchParams(window.location.search).get("schema_change")).toBe("change-1");
  });

  test("links a parent revision of another branch to that branch's schema changes", async () => {
    // GIVEN
    window.history.replaceState(null, "", "?branch=branch-1");
    mockHistory();
    detailApiMock.mockResolvedValue(
      generateSchemaChangeApiResult(
        generateDetailWire({
          ...NEWEST,
          branch: "branch-1",
          parent: {
            id: "change-on-main",
            name: "00001_infraendpoint_add",
            branch: "main",
            version: 1,
          },
        })
      )
    );

    // WHEN
    const component = await render(<SchemaMigrationsPage />);

    // THEN
    await expect
      .element(component.getByText("Follows schema revision 00001 of main"))
      .toBeVisible();
    const link = component.getByRole("link", { name: "00001" });
    const href = new URL(link.element().getAttribute("href") ?? "", window.location.origin);
    expect(href.pathname).toBe("/schema-migrations");
    // The default branch is the one whose URL has no branch.
    expect(href.searchParams.get("branch")).toBeNull();
    expect(href.searchParams.get("schema_change")).toBe("change-on-main");
    await expect
      .element(component.getByRole("button", { name: /View the parent revision/ }))
      .not.toBeInTheDocument();
  });

  function mockOperationsOfEachEffect() {
    const noMigration = (position: number, element: string) =>
      generateOperationWire({ position, operation_type: "ELEMENT_ADD", element_name: element });
    operationsApiMock.mockResolvedValue(
      generateOperationsApiResult("change-2", [
        noMigration(0, "a"),
        noMigration(1, "b"),
        noMigration(2, "c"),
        noMigration(3, "d"),
        generateOperationWire(
          { position: 4, operation_type: "ELEMENT_REMOVE", element_name: "legacy_code" },
          2,
          ["APPLIED", "APPLIED"]
        ),
        generateOperationWire({ position: 5 }, 3, ["APPLIED", "FAILED", "CANCELLED"]),
      ])
    );
  }

  test("lists operations with a recorded failure first, opened, then those that deleted or changed data, then the rest", async () => {
    // GIVEN
    mockHistory();
    mockOperationsOfEachEffect();

    // WHEN
    const component = await render(<SchemaMigrationsPage />);

    // THEN
    const operations = component.getByRole("region", { name: "6 operations" });
    const sections = operations.getByRole("heading", { level: 3 });
    await expect.element(sections.nth(0)).toHaveTextContent("Failed in at least one attempt1");
    await expect
      .element(component.getByRole("list", { name: "Operations by effect" }))
      .toMatchTextContent(/1 with a recorded failure/);
    await expect.element(sections.nth(1)).toHaveTextContent("Removal operations with migrations1");
    await expect.element(sections.nth(2)).toHaveTextContent("No migration4");
    await expect
      .element(operations.getByRole("button", { name: /Make shortname of LocationSite mandatory/ }))
      .toHaveAttribute("aria-expanded", "true");
    await expect
      .element(operations.getByRole("button", { name: /Remove the attribute legacy_code/ }))
      .toHaveAccessibleName(/2 migrations$/);
    await expect
      .element(operations.getByRole("button", { name: /Add the attribute a to LocationSite/ }))
      .not.toBeInTheDocument();
  });

  test("shows the operations that changed no data when the reader asks for them", async () => {
    // GIVEN
    mockHistory();
    mockOperationsOfEachEffect();
    const component = await render(<SchemaMigrationsPage />);
    const operations = component.getByRole("region", { name: "6 operations" });

    // WHEN
    await component.getByRole("button", { name: "Show the 4 operations" }).click();

    // THEN
    await expect
      .element(operations.getByRole("button", { name: /Add the attribute a to LocationSite/ }))
      .toBeVisible();
  });

  test("says what an applied schema change did to the data", async () => {
    // GIVEN
    mockHistory();
    operationsApiMock.mockResolvedValue(
      generateOperationsApiResult("change-2", [
        generateOperationWire({ position: 0 }, 1, ["APPLIED"]),
        generateOperationWire(
          { position: 1, operation_type: "ELEMENT_REMOVE", element_name: "legacy_code" },
          2,
          ["APPLIED", "APPLIED"]
        ),
      ])
    );

    // WHEN
    const component = await render(<SchemaMigrationsPage />);

    // THEN
    await expect
      .element(component.getByRole("list", { name: "Operations by effect" }))
      .toHaveTextContent("1 with migrations for removal1 with migrations for other changes");
    const sections = component
      .getByRole("region", { name: "2 operations" })
      .getByRole("heading", { level: 3 });
    await expect.element(sections.nth(0)).toHaveTextContent("Removal operations with migrations1");
    await expect.element(sections.nth(1)).toHaveTextContent("Other operations with migrations1");
  });

  test("reads the operations again when the reader tries again after a failure", async () => {
    // GIVEN
    mockHistory();
    operationsApiMock.mockRejectedValueOnce(new Error("Network error"));
    const component = await render(<SchemaMigrationsPage />);
    await expect
      .element(component.getByText("Could not load the operations: Network error"))
      .toBeVisible();

    // WHEN
    await component.getByRole("button", { name: "Try again" }).click();

    // THEN
    await expect
      .element(component.getByRole("button", { name: /LocationSite\.shortname/ }))
      .toBeVisible();
  });

  test("moves to the older schema change, and focuses its title", async () => {
    // GIVEN
    mockThreeChanges();
    const component = await render(<SchemaMigrationsPage />);
    const { pager, older } = getPager(component);
    await expect.element(pager.getByText("1 / 3", { exact: true })).toBeVisible();

    // WHEN
    await older.click();

    // THEN
    await expect.element(component.getByRole("heading", { name: PREVIOUS_TITLE })).toHaveFocus();
    await expect.element(pager.getByText("2 / 3", { exact: true })).toBeVisible();
    // The URL updates after the render.
    await expect
      .poll(() => new URLSearchParams(window.location.search).get("schema_change"))
      .toBe("change-1");
    await expect
      .element(component.getByRole("complementary").getByRole("button", { name: /DcimDevice/ }))
      .toHaveAttribute("aria-current", "true");
  });

  test("does not refocus a paged title after a failed refresh recovers", async () => {
    mockThreeChanges();
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const component = await render(
      <QueryClientProvider client={client}>
        <input aria-label="Notes" />
        <SchemaMigrationsPage />
      </QueryClientProvider>
    );
    await getPager(component).older.click();
    const title = component.getByRole("heading", { name: PREVIOUS_TITLE });
    await expect.element(title).toHaveFocus();
    const detail = {
      queryKey: schemaChangesQueryKeys.detail({
        branchName: "test-branch",
        schemaChangeId: PREVIOUS.id,
      }),
    };
    detailApiMock.mockRejectedValueOnce(new Error("Offline"));
    await client.refetchQueries(detail);
    await expect
      .element(component.getByText(/Could not load the schema change: Offline/))
      .toBeVisible();

    const notes = component.getByRole("textbox", { name: "Notes" });
    await notes.click();
    await client.refetchQueries(detail);

    await expect.element(title).toBeVisible();
    await expect.element(notes).toHaveFocus();
  });

  test("moves back to the newer schema change, and focuses its title", async () => {
    // GIVEN
    mockThreeChanges();
    const component = await render(<SchemaMigrationsPage />);
    const { pager, newer, older } = getPager(component);
    await older.click();
    await expect.element(component.getByRole("heading", { name: PREVIOUS_TITLE })).toHaveFocus();

    // WHEN
    await newer.click();

    // THEN
    await expect.element(component.getByRole("heading", { name: NEWEST_TITLE })).toHaveFocus();
    await expect.element(pager.getByText("1 / 3", { exact: true })).toBeVisible();
    await expect
      .poll(() => new URLSearchParams(window.location.search).get("schema_change"))
      .toBe("change-2");
  });

  test("disables the button that leads past the newest schema change, and says why", async () => {
    // GIVEN
    mockThreeChanges();

    // WHEN
    const component = await render(<SchemaMigrationsPage />);

    // THEN
    const { newer, older } = getPager(component);
    await expect.element(newer).toHaveAttribute("aria-disabled", "true");
    await expect
      .element(newer)
      .toHaveAccessibleName("Newer: This is the newest schema change of test-branch.");
    await expect.element(older).not.toHaveAttribute("aria-disabled");
  });

  test("disables the button that leads past the oldest schema change, and says why", async () => {
    // GIVEN
    mockThreeChanges();
    const component = await render(<SchemaMigrationsPage />);
    const { newer, older } = getPager(component);
    await older.click();
    await expect.element(component.getByRole("heading", { name: PREVIOUS_TITLE })).toBeVisible();

    // WHEN
    await older.click();

    // THEN
    await expect.element(component.getByRole("heading", { name: OLDEST_TITLE })).toBeVisible();
    await expect.element(older).toHaveAttribute("aria-disabled", "true");
    await expect
      .element(older)
      .toHaveAccessibleName("Older: This is the oldest schema change of test-branch.");
    await expect.element(newer).not.toHaveAttribute("aria-disabled");
  });

  test("moves to the older schema change with the ] key", async () => {
    // GIVEN
    mockThreeChanges();
    const component = await render(<SchemaMigrationsPage />);
    await expect.element(component.getByRole("heading", { name: NEWEST_TITLE })).toBeVisible();

    // WHEN
    await userEvent.keyboard("]");

    // THEN
    await expect.element(component.getByRole("heading", { name: PREVIOUS_TITLE })).toBeVisible();
  });

  test("accepts brackets typed with Option on international keyboards", async () => {
    mockThreeChanges();
    const component = await render(<SchemaMigrationsPage />);
    await expect.element(component.getByRole("heading", { name: NEWEST_TITLE })).toBeVisible();

    document.dispatchEvent(new KeyboardEvent("keydown", { key: "]", altKey: true }));

    await expect.element(component.getByRole("heading", { name: PREVIOUS_TITLE })).toBeVisible();
  });

  test("moves to the newer schema change with the [ key", async () => {
    // GIVEN
    mockThreeChanges();
    const component = await render(<SchemaMigrationsPage />);
    await expect.element(component.getByRole("heading", { name: NEWEST_TITLE })).toBeVisible();
    await userEvent.keyboard("]");
    await expect.element(component.getByRole("heading", { name: PREVIOUS_TITLE })).toBeVisible();
    await userEvent.keyboard("]");
    await expect.element(component.getByRole("heading", { name: OLDEST_TITLE })).toBeVisible();

    // WHEN
    await userEvent.keyboard("[[");

    // THEN
    await expect.element(component.getByRole("heading", { name: PREVIOUS_TITLE })).toBeVisible();
    await expect
      .poll(() => new URLSearchParams(window.location.search).get("schema_change"))
      .toBe("change-1");
  });

  test("loads the next page of the history to move past the last schema change loaded", async () => {
    // GIVEN
    mockThreeChanges({ isPaged: true });
    window.history.replaceState(null, "", "?schema_change=change-1");
    const component = await render(<SchemaMigrationsPage />);
    const { pager, older } = getPager(component);
    await expect.element(pager.getByText("2 / 51", { exact: true })).toBeVisible();

    // WHEN
    await older.click();

    // THEN
    await expect.element(component.getByRole("heading", { name: OLDEST_TITLE })).toBeVisible();
    await expect.element(pager.getByText("3 / 51", { exact: true })).toBeVisible();
    expect(listApiMock).toHaveBeenCalledWith(
      expect.objectContaining({ limit: HISTORY_PAGE_SIZE, offset: HISTORY_PAGE_SIZE })
    );
  });

  test("keeps a newer selection when a requested older page arrives late", async ({
    onTestFinished,
  }) => {
    // Let the pager request the next page before infinite scrolling preloads it.
    const observe = vi
      .spyOn(IntersectionObserver.prototype, "observe")
      .mockImplementation(() => {});
    onTestFinished(() => {
      observe.mockRestore();
    });
    mockThreeChanges({ isPaged: true });
    let finishPage!: () => void;
    const pending = new Promise<void>((resolve) => {
      finishPage = resolve;
    });
    listApiMock.mockImplementation(async ({ offset }) => {
      if (offset === 0)
        return generateSchemaChangesApiResult([NEWEST, PREVIOUS], HISTORY_PAGE_SIZE + 1);
      await pending;
      return generateSchemaChangesApiResult([OLDEST], HISTORY_PAGE_SIZE + 1);
    });
    window.history.replaceState(null, "", "?schema_change=change-1");
    const component = await render(<SchemaMigrationsPage />);
    const { older, newer } = getPager(component);
    await older.click();
    await expect.element(component.getByLabelText("Loading older schema changes")).toBeVisible();

    await newer.click();
    await expect.element(component.getByRole("heading", { name: NEWEST_TITLE })).toBeVisible();
    finishPage();

    const history = component.getByRole("complementary", { name: /Schema changes of/ });
    await expect.element(history.getByText(OLDEST_TITLE)).toBeVisible();
    await expect.element(component.getByRole("heading", { name: NEWEST_TITLE })).toBeVisible();
  });

  test("stops loading the history when a page fails while it looks for a linked schema change", async () => {
    // GIVEN
    mockThreeChanges({ isPaged: true });
    listApiMock.mockImplementation(async ({ offset }) => {
      if (offset === 0) {
        return generateSchemaChangesApiResult([NEWEST, PREVIOUS], HISTORY_PAGE_SIZE + 1);
      }
      await new Promise((resolve) => setTimeout(resolve, PAGE_READ_DELAY_MS));
      throw new Error("The server stopped");
    });
    window.history.replaceState(null, "", "?schema_change=change-0");

    // WHEN
    const component = await render(<SchemaMigrationsPage />);

    // THEN
    await expect.element(component.getByText("Could not load older schema changes.")).toBeVisible();
    await new Promise((resolve) => setTimeout(resolve, HISTORY_RETRY_WAIT_MS));
    const nextPageReads = listApiMock.mock.calls.filter(
      ([{ offset }]) => offset === HISTORY_PAGE_SIZE
    );
    expect(nextPageReads).toHaveLength(1);
    await expect
      .element(component.getByRole("complementary", { name: /Schema changes of/ }))
      .toBeVisible();
    listApiMock.mockResolvedValueOnce(
      generateSchemaChangesApiResult([OLDEST], HISTORY_PAGE_SIZE + 1)
    );
    await component.getByRole("button", { name: "Retry" }).click();
    await expect
      .element(component.getByText("Could not load older schema changes."))
      .not.toBeInTheDocument();
    expect(listApiMock.mock.calls.map(([params]) => params.offset)).toEqual([
      0,
      HISTORY_PAGE_SIZE,
      HISTORY_PAGE_SIZE,
    ]);
  });

  test("links a failed load to its error without numbering it or counting it as a revision", async () => {
    mockHistory();
    const error = "No numbers remain in the asset pool.";
    const failed = generateDetailWire({
      ...PREVIOUS,
      id: "failed-9",
      version: null,
      status: "FAILED",
      applied_at: null,
      steps: {
        count: 1,
        edges: [
          {
            node: generateStepWire({
              status: "FAILED",
              error,
              application: { ...generateStepWire().application, status: "FAILED", error },
            }),
          },
        ],
      },
    });
    vi.mocked(getFailedSchemaLoadsFromApi).mockResolvedValue({
      data: { InfrahubSchemaChange: { count: 1, edges: [{ node: failed }] } },
    });
    detailApiMock.mockImplementation(async ({ schemaChangeId }) =>
      generateSchemaChangeApiResult(
        schemaChangeId === failed.id ? failed : generateDetailWire(NEWEST)
      )
    );
    const component = await render(<SchemaMigrationsPage />);
    const link = component.getByRole("link", { name: /Last failed load/ });
    await expect.element(link).toMatchTextContent(error);
    await expect
      .element(link)
      .toHaveAttribute("href", expect.stringContaining("schema_change=failed-9"));
    await expect.element(getPager(component).pager).toMatchTextContent("1 / 2");

    await link.click();

    await expect.element(component.getByRole("heading", { name: PREVIOUS_TITLE })).toBeVisible();
    await expect
      .element(component.getByRole("list", { name: "Result of the schema change" }))
      .toMatchTextContent(error);
    await expect
      .element(component.getByText("This schema change has not run yet."))
      .not.toBeInTheDocument();
    await expect.element(component.getByText(/^Revision 0/)).not.toBeInTheDocument();
    await expect.element(getPager(component).pager).not.toBeInTheDocument();
    expect(listApiMock).toHaveBeenCalledTimes(1);
  });

  test("refreshes failed attempts when a running load leaves the list with no row selected", async () => {
    mockHistory();
    let finishRead!: () => void;
    const pending = new Promise<void>((resolve) => {
      finishRead = resolve;
    });
    vi.mocked(getFailedSchemaLoadsFromApi).mockImplementationOnce(async () => {
      await pending;
      return { data: { InfrahubSchemaChange: { count: 0, edges: [] } } };
    });
    const running = generateSummaryWire({
      ...PREVIOUS,
      created_at: "2026-12-01T10:01:00Z",
      status: "RUNNING",
      version: null,
      applied_at: null,
    });
    listApiMock
      .mockResolvedValueOnce(generateSchemaChangesApiResult([running, NEWEST]))
      .mockResolvedValue(generateSchemaChangesApiResult([NEWEST]));
    detailApiMock.mockImplementation(async ({ schemaChangeId }) =>
      generateSchemaChangeApiResult(
        generateDetailWire(schemaChangeId === running.id ? running : NEWEST)
      )
    );
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const component = await render(
      <QueryClientProvider client={client}>
        <SchemaMigrationsPage />
      </QueryClientProvider>
    );
    await expect.element(component.getByRole("heading", { name: PREVIOUS_TITLE })).toBeVisible();
    await expect
      .poll(() => new URLSearchParams(window.location.search).get("schema_change"))
      .toBe(running.id);
    const failed = {
      id: running.id,
      created_at: running.created_at,
      steps: { edges: [{ node: { error: null, application: { error: "Allocation failed" } } }] },
    };
    vi.mocked(getFailedSchemaLoadsFromApi).mockResolvedValue({
      data: { InfrahubSchemaChange: { count: 1, edges: [{ node: failed }] } },
    });

    detailApiMock.mockImplementation(async ({ schemaChangeId }) =>
      generateSchemaChangeApiResult(
        generateDetailWire(
          schemaChangeId === running.id
            ? {
                ...running,
                status: "FAILED",
                steps: {
                  count: 1,
                  edges: [
                    {
                      node: generateStepWire({
                        status: "FAILED",
                        error: "Allocation failed",
                        application: { ...generateStepWire().application, status: "FAILED" },
                      }),
                    },
                  ],
                },
              }
            : NEWEST
        )
      )
    );
    await client.invalidateQueries({
      queryKey: schemaChangesQueryKeys.list({
        branchName: "test-branch",
        limit: HISTORY_PAGE_SIZE,
      }),
    });

    await expect
      .element(component.getByRole("button", { name: /^running/ }))
      .not.toBeInTheDocument();
    await expect.element(component.getByRole("heading", { name: PREVIOUS_TITLE })).toBeVisible();
    await client.invalidateQueries({
      queryKey: schemaChangesQueryKeys.detail({
        branchName: "test-branch",
        schemaChangeId: running.id,
      }),
    });
    finishRead();
    await expect
      .element(component.getByRole("link", { name: /Last failed load/ }))
      .toMatchTextContent("Allocation failed");
    await expect
      .element(component.getByRole("list", { name: "Result of the schema change" }))
      .toMatchTextContent("Allocation failed");
    await component.getByRole("button", { name: /00002 Make shortname/ }).click();
    await expect.element(getPager(component).pager).toMatchTextContent("1 / 1");
  });

  test("opens the newest revision from a broken link even when a failure is newer", async () => {
    window.history.replaceState(null, "", "?schema_change=change-gone");
    mockHistory();
    vi.mocked(getFailedSchemaLoadsFromApi).mockResolvedValue({
      data: {
        InfrahubSchemaChange: {
          count: 1,
          edges: [
            { node: { id: "failure", created_at: "2026-12-01T10:01:00Z", steps: { edges: [] } } },
          ],
        },
      },
    });
    const component = await render(<SchemaMigrationsPage />);
    await expect.element(component.getByRole("link", { name: /Last failed load/ })).toBeVisible();

    await component.getByRole("button", { name: "View the newest schema revision" }).click();

    await expect.element(component.getByRole("heading", { name: NEWEST_TITLE })).toBeVisible();
  });

  test("opens failed attempts on a branch without revisions, including earlier failures", async () => {
    mockHistory();
    listApiMock.mockResolvedValue(generateSchemaChangesApiResult([]));
    const failed = generateDetailWire({
      ...PREVIOUS,
      status: "FAILED",
      version: null,
      applied_at: null,
    });
    const older = generateDetailWire({
      ...OLDEST,
      status: "FAILED",
      version: null,
      applied_at: null,
    });
    detailApiMock.mockImplementation(async ({ schemaChangeId }) =>
      generateSchemaChangeApiResult(schemaChangeId === failed.id ? failed : older)
    );
    vi.mocked(getFailedSchemaLoadsFromApi).mockResolvedValue({
      data: { InfrahubSchemaChange: { count: 2, edges: [{ node: failed }, { node: older }] } },
    });
    const component = await render(<SchemaMigrationsPage />);

    await expect.element(component.getByRole("heading", { name: PREVIOUS_TITLE })).toBeVisible();
    await component.getByText("Earlier failed loads").click();
    await component.getByRole("link", { name: /^Failed load/ }).click();
    await expect.element(component.getByRole("heading", { name: OLDEST_TITLE })).toBeVisible();
    await expect.element(getPager(component).pager).not.toBeInTheDocument();
  });

  test("retries an older page of failures without losing the latest attempt", async () => {
    mockHistory();
    const count = HISTORY_PAGE_SIZE + 1;
    const failure = (id: string) => ({
      node: { id, created_at: "2025-01-01T10:01:00Z", steps: { edges: [] } },
    });
    const edges = Array.from({ length: HISTORY_PAGE_SIZE }, (_, index) =>
      failure(`failed-${index}`)
    );
    const api = vi
      .mocked(getFailedSchemaLoadsFromApi)
      .mockResolvedValueOnce({ data: { InfrahubSchemaChange: { count, edges } } })
      .mockRejectedValueOnce(new Error("offline"))
      .mockResolvedValueOnce({
        data: { InfrahubSchemaChange: { count, edges: [failure("oldest")] } },
      });
    const component = await render(<SchemaMigrationsPage />);
    await component.getByText("Earlier failed loads").click();
    await component.getByRole("button", { name: "Load older attempts" }).click();
    const attempts = component.getByRole("region", { name: "Failed schema loads" });
    await expect.element(attempts.getByRole("link", { name: /Last failed load/ })).toBeVisible();
    await attempts.getByRole("button", { name: "Retry" }).click();
    await expect
      .element(attempts.getByRole("link").last())
      .toHaveAttribute("href", expect.stringContaining("schema_change=oldest"));
    await expect
      .element(attempts.getByRole("button", { name: "Load older attempts" }))
      .not.toBeInTheDocument();
    expect(api).toHaveBeenLastCalledWith({
      branchName: "test-branch",
      limit: HISTORY_PAGE_SIZE,
      offset: HISTORY_PAGE_SIZE,
    });
    expect(listApiMock).toHaveBeenCalledTimes(1);
  });

  test("can retry failed attempts independently of the revisions", async () => {
    mockHistory();
    vi.mocked(getFailedSchemaLoadsFromApi).mockRejectedValueOnce(new Error("offline"));
    const component = await render(<SchemaMigrationsPage />);
    const alert = component
      .getByRole("alert")
      .filter({ hasText: "Could not read failed schema loads." });
    await expect.element(alert).toBeVisible();
    await expect.element(component.getByRole("heading", { name: NEWEST_TITLE })).toBeVisible();
    await alert.getByRole("button", { name: "Retry" }).click();
    await expect.element(alert).not.toBeInTheDocument();
    expect(listApiMock).toHaveBeenCalledTimes(1);
  });

  test("keeps the labels and the places of the buttons when it moves", async () => {
    // GIVEN
    mockThreeChanges();
    window.history.replaceState(null, "", "?schema_change=change-1");
    const component = await render(<SchemaMigrationsPage />);
    const { newer, older } = getPager(component);
    await expect.element(component.getByRole("heading", { name: PREVIOUS_TITLE })).toBeVisible();
    const before = [newer, older].map((button) => ({
      text: button.element().textContent,
      box: button.element().getBoundingClientRect().toJSON(),
    }));

    // WHEN
    await older.click();
    await expect.element(component.getByRole("heading", { name: OLDEST_TITLE })).toBeVisible();

    // THEN
    const after = [newer, older].map((button) => ({
      text: button.element().textContent,
      box: button.element().getBoundingClientRect().toJSON(),
    }));
    expect(after).toEqual(before);
  });
});
