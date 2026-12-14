import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { BranchContext } from "@/entities/branches/ui/branches-provider";
import { useDefaultBranch } from "@/entities/branches/ui/hooks/use-default-branch";
import { getSchemaChangeFromApi } from "@/entities/schema-changes/api/get-schema-change-from-api";
import { getSchemaChangeOperationMigrationsFromApi } from "@/entities/schema-changes/api/get-schema-change-operation-migrations-from-api";
import { getSchemaChangeOperationsFromApi } from "@/entities/schema-changes/api/get-schema-change-operations-from-api";
import { getSchemaChangesFromApi } from "@/entities/schema-changes/api/get-schema-changes-from-api";

import { render } from "../../../../tests/components/render";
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
import { SchemaChangesPage } from "./schema-changes-page";

vi.mock("@/entities/authentication/ui/auth-provider");
vi.mock("@/entities/branches/ui/hooks/use-default-branch");
vi.mock("@/entities/schema-changes/api/get-schema-changes-from-api");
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
const FAILED = generateSummaryWire({
  id: "change-1",
  name: "devicesite_rename",
  status: "FAILED",
  version: null,
  applied_at: null,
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

function mockHistory() {
  listApiMock.mockResolvedValue(generateSchemaChangesApiResult([NEWEST, FAILED]));
  detailApiMock.mockImplementation(async ({ offset }) =>
    generateSchemaChangeApiResult(
      offset === 0
        ? generateDetailWire({ ...NEWEST })
        : generateDetailWire({ ...FAILED, steps: { count: 0, edges: [] } })
    )
  );
  operationsApiMock.mockImplementation(async ({ changeOffset }) =>
    changeOffset === 0
      ? generateOperationsApiResult("change-2", [generateOperationWire({}, MIGRATION_COUNT)])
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

describe("SchemaChangesPage", () => {
  beforeEach(() => {
    mockAuthentication(true);
    vi.mocked(useDefaultBranch).mockReturnValue(generateBranch({ name: "main", is_default: true }));
  });

  afterEach(() => {
    vi.resetAllMocks();
    window.history.replaceState(null, "", window.location.pathname);
  });

  test("asks a visitor who is not logged in to log in, without reading the history", async () => {
    // GIVEN
    mockAuthentication(false);

    // WHEN
    const component = await render(<SchemaChangesPage />);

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
    const component = await render(<SchemaChangesPage />);

    // THEN
    await expect.element(component.getByText("No schema changes")).toBeVisible();
    await expect
      .element(component.getByText("Branch test-branch has no schema change yet."))
      .toBeVisible();
  });

  test("shows the error when the history cannot be read", async () => {
    // GIVEN
    listApiMock.mockResolvedValue({
      ...generateSchemaChangesApiResult([]),
      errors: [{ message: "Authentication is required to perform this operation" }],
    });

    // WHEN
    const component = await render(<SchemaChangesPage />);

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
    const component = await render(<SchemaChangesPage />);

    // THEN
    const history = component.getByRole("complementary", { name: "Schema changes of test-branch" });
    const rows = history.getByRole("button");
    await expect
      .element(rows.nth(0))
      .toHaveAccessibleName(/^00002 Make shortname of LocationSite mandatory /);
    await expect.element(rows.nth(0)).toHaveAttribute("aria-current", "true");
    await expect
      .element(rows.nth(1))
      .toHaveAccessibleName(
        /^failed Add the attribute serial to DcimDevice, and 1 more operation /
      );
    await expect
      .element(component.getByRole("heading", { name: "Make shortname of LocationSite mandatory" }))
      .toBeVisible();
  });

  test("selects a schema change in the URL when its row is pressed", async () => {
    // GIVEN
    mockHistory();
    const component = await render(<SchemaChangesPage />);

    // WHEN
    await component.getByRole("button", { name: /Add the attribute serial to DcimDevice/ }).click();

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
    const component = await render(<SchemaChangesPage />);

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
    const component = await render(<SchemaChangesPage />);
    await component.getByRole("button", { name: /LocationSite\.shortname/ }).click();
    const pager = component.getByRole("navigation", {
      name: "Pages of the migrations of LocationSite.shortname",
    });

    // WHEN
    await pager.getByRole("button", { name: "Next" }).click();

    // THEN
    await expect.element(component.getByText("LocationKind11.shortname.optional")).toBeVisible();
    await expect.element(component.getByText("LocationKind12.shortname.optional")).toBeVisible();
    await expect
      .element(component.getByText("LocationKind1.shortname.optional", { exact: true }))
      .not.toBeInTheDocument();
    expect(operationMigrationsApiMock).toHaveBeenLastCalledWith(
      expect.objectContaining({ changeOffset: 0, operationOffset: 0, limit: 10, offset: 10 })
    );
  });

  test("shows the steps that applied the schema change, with the nodes that fail a validation", async () => {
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
    const component = await render(<SchemaChangesPage />);

    // THEN
    await expect.element(component.getByText("Merge of branch-1 into main")).toBeVisible();
    await expect.element(component.getByText("2 nodes have no shortname")).toBeVisible();
    await expect.element(component.getByText("2 failing nodes")).toBeVisible();
    await expect.element(component.getByRole("link", { name: "Paris" })).toBeVisible();
    // The merge validated the data of the default branch, whatever branch the page shows.
    const href = component.getByRole("link", { name: "Paris" }).element().getAttribute("href");
    expect(new URL(href ?? "", window.location.origin).searchParams.get("branch")).toBeNull();
    await expect.element(component.getByText("1 node you cannot view")).toBeVisible();
  });

  test("offers the last page when the page in the URL is past the end of the history", async () => {
    // GIVEN
    window.history.replaceState(null, "", "?schema_changes_page=3");
    listApiMock.mockImplementation(async ({ offset }) =>
      offset === 0
        ? generateSchemaChangesApiResult([NEWEST, FAILED])
        : generateSchemaChangesApiResult([], 2)
    );
    detailApiMock.mockResolvedValue(generateSchemaChangeApiResult(generateDetailWire(NEWEST)));
    operationsApiMock.mockResolvedValue(generateOperationsApiResult("change-2", []));
    const component = await render(<SchemaChangesPage />);
    await expect.element(component.getByText("Page 3 doesn't exist.")).toBeVisible();

    // WHEN
    await component.getByRole("button", { name: "Go to last page" }).click();

    // THEN
    await expect
      .element(component.getByRole("heading", { name: "Make shortname of LocationSite mandatory" }))
      .toBeVisible();
    await expect
      .poll(() => new URLSearchParams(window.location.search).get("schema_changes_page"))
      .toBeNull();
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
      generateSchemaChangesApiResult(branchName === "branch-b" ? [OTHER] : [NEWEST, FAILED])
    );
    detailApiMock.mockImplementation(async ({ branchName, offset }) => {
      if (branchName === "branch-b")
        return generateSchemaChangeApiResult(generateDetailWire(OTHER));
      return generateSchemaChangeApiResult(
        offset === 0
          ? generateDetailWire(NEWEST)
          : generateDetailWire({ ...FAILED, steps: { count: 0, edges: [] } })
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
          <SchemaChangesPage />
        </BranchContext>
      );
    }
    const component = await render(<PageOnBranch branchName="branch-a" />);
    await component.getByRole("button", { name: /Add the attribute serial to DcimDevice/ }).click();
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

  test("offers the newest schema change when the branch has none with the selected ID", async () => {
    // GIVEN
    window.history.replaceState(null, "", "?schema_change=change-gone");
    mockHistory();
    const component = await render(<SchemaChangesPage />);
    await expect
      .element(component.getByText("This branch has no schema change with this ID."))
      .toBeVisible();

    // WHEN
    await component.getByRole("button", { name: "View the newest schema change" }).click();

    // THEN
    await expect
      .element(component.getByRole("heading", { name: "Make shortname of LocationSite mandatory" }))
      .toBeVisible();
    await expect
      .poll(() => new URLSearchParams(window.location.search).get("schema_change"))
      .toBeNull();
  });

  test("links a failing node to the branch whose data the load validated", async () => {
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
    const component = await render(<SchemaChangesPage />);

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
    const component = await render(<SchemaChangesPage />);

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
      .toHaveTextContent("1 changed data");
  });

  test("moves to the group of operations that a count of the summary names", async () => {
    // GIVEN
    mockHistory();
    const component = await render(<SchemaChangesPage />);

    // WHEN
    await component.getByRole("link", { name: "1 changed data" }).click();

    // THEN
    await expect
      .poll(() => document.activeElement?.id)
      .toBe("schema-change-operations-CHANGED_DATA");
  });

  test("shows the error of a failed schema change with the step that failed, and moves to its failing nodes", async () => {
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
    const component = await render(<SchemaChangesPage />);
    const result = component.getByRole("list", { name: "Result of the schema change" });
    await expect.element(result).toMatchTextContent("Merge of branch-1 into main failed");
    await expect.element(result).toMatchTextContent("2 nodes have no shortname");

    // WHEN
    await result.getByRole("link", { name: "View the failing nodes" }).click();

    // THEN
    await expect.poll(() => document.activeElement?.id).toBe("schema-change-step-step-merge");
  });

  test("opens the parent revision when the history lists it", async () => {
    // GIVEN
    mockHistory();
    detailApiMock.mockImplementation(async ({ offset }) =>
      generateSchemaChangeApiResult(
        offset === 0
          ? generateDetailWire({
              ...NEWEST,
              parent: { id: "change-1", name: "00001_devicesite_rename", version: 1 },
            })
          : generateDetailWire({ ...FAILED, steps: { count: 0, edges: [] } })
      )
    );
    const component = await render(<SchemaChangesPage />);

    // WHEN
    await component.getByRole("button", { name: "View the parent revision 00001" }).click();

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

  test("names a parent revision that the history does not list, without a button to open it", async () => {
    // GIVEN
    mockHistory();
    detailApiMock.mockResolvedValue(
      generateSchemaChangeApiResult(
        generateDetailWire({
          ...NEWEST,
          parent: { id: "change-on-main", name: "00001_infraendpoint_add", version: 1 },
        })
      )
    );

    // WHEN
    const component = await render(<SchemaChangesPage />);

    // THEN
    await expect.element(component.getByText("Follows revision 00001")).toBeVisible();
    await expect
      .element(component.getByRole("button", { name: /View the parent revision/ }))
      .not.toBeInTheDocument();
  });

  test("links a schema change of a branch to the comparison of the branch's schema with the default branch", async () => {
    // GIVEN
    mockHistory();
    detailApiMock.mockResolvedValue(
      generateSchemaChangeApiResult(generateDetailWire({ ...NEWEST, branch: "test-branch" }))
    );

    // WHEN
    const component = await render(<SchemaChangesPage />);

    // THEN
    const link = component.getByRole("link", {
      name: "Compare the schema of the branch with main",
    });
    await expect.element(link).toBeVisible();
    const href = link.element().getAttribute("href") ?? "";
    expect(new URL(href, window.location.origin).pathname).toBe("/branches/test-branch/schema");
  });

  test("lists the failed operations first, opened, then those that deleted or changed data, then the rest", async () => {
    // GIVEN
    mockHistory();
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
          2
        ),
        generateOperationWire({ position: 5 }, 3, ["APPLIED", "FAILED", "CANCELLED"]),
      ])
    );

    // WHEN
    const component = await render(<SchemaChangesPage />);

    // THEN
    const operations = component.getByRole("region", { name: "6 operations" });
    const sections = operations.getByRole("heading", { level: 3 });
    await expect.element(sections.nth(0)).toHaveTextContent("Failed1");
    await expect.element(sections.nth(1)).toHaveTextContent("Deleted data1");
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

    // WHEN
    await component.getByRole("button", { name: "Show the 4 operations" }).click();

    // THEN
    await expect
      .element(operations.getByRole("button", { name: /Add the attribute a to LocationSite/ }))
      .toBeVisible();
  });

  test("reads the operations again when the reader tries again after a failure", async () => {
    // GIVEN
    mockHistory();
    // The query retries a failed read once on its own before it shows the failure.
    operationsApiMock
      .mockRejectedValueOnce(new Error("Network error"))
      .mockRejectedValueOnce(new Error("Network error"));
    const component = await render(<SchemaChangesPage />);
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
});
