import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { getSchemaChangeFromApi } from "@/entities/schema-changes/api/get-schema-change-from-api";
import { getSchemaChangeOperationMigrationsFromApi } from "@/entities/schema-changes/api/get-schema-change-operation-migrations-from-api";
import { getSchemaChangeOperationsFromApi } from "@/entities/schema-changes/api/get-schema-change-operations-from-api";
import { getSchemaChangesFromApi } from "@/entities/schema-changes/api/get-schema-changes-from-api";

import { render } from "../../../../tests/components/render";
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
      .toHaveAccessibleName(/^2 Make shortname of LocationSite mandatory /);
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
    await expect.element(component.getByText("Stated")).toBeVisible();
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
    await pager.getByRole("button", { name: "Next page" }).click();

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
    await expect.element(component.getByText("1 node you cannot view")).toBeVisible();
  });
});
