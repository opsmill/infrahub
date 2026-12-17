import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { useDefaultBranch } from "@/entities/branches/ui/hooks/use-default-branch";
import { hasGlobalPermission } from "@/entities/permission/domain/use-cases/has-global-permission";
import { getSchemaChangesFromApi } from "@/entities/schema-changes/api/get-schema-changes-from-api";
import { getStagedSchemaChangeFromApi } from "@/entities/schema-changes/api/get-staged-schema-change-from-api";

import { render } from "../../../../tests/components/render";
import { generateBranch } from "../../../../tests/fake/branch";
import {
  generateSchemaChangesApiResult,
  generateSummaryWire,
} from "../../../../tests/fake/schema-change";
import { BranchSchemaSummary } from "./branch-schema-summary";

vi.mock("@/entities/authentication/ui/auth-provider");
vi.mock("@/entities/branches/ui/hooks/use-default-branch");
vi.mock("@/entities/permission/domain/use-cases/has-global-permission");
vi.mock("@/entities/schema-changes/api/get-schema-changes-from-api");
vi.mock("@/entities/schema-changes/api/get-staged-schema-change-from-api");

const BRANCH = "add-serial";
const STAGED_NAME = "locationrack_height_update_and_3_more";

function mockStaged() {
  vi.mocked(getStagedSchemaChangeFromApi).mockResolvedValue({
    data: {
      InfrahubSchemaChange: {
        edges: [
          {
            node: {
              id: "staged-1",
              name: STAGED_NAME,
              impact: {
                status: "DONE",
                calculated_at: "2026-12-15T09:00:00Z",
                out_of_date: false,
                schema_error: null,
                invalid_operations: [{ position: 1 }],
                steps: { edges: [] },
              },
              steps: { count: 0, edges: [] },
            },
          },
        ],
      },
    },
  });
}

describe("BranchSchemaSummary", () => {
  beforeEach(() => {
    vi.mocked(useAuth).mockReturnValue({
      accessToken: "token",
      isAuthenticated: true,
      setToken: () => {},
      user: { id: "user-1" },
    });
    vi.mocked(useDefaultBranch).mockReturnValue(generateBranch({ name: "main", is_default: true }));
    vi.mocked(getSchemaChangesFromApi).mockResolvedValue(
      generateSchemaChangesApiResult([
        generateSummaryWire({ id: "change-10", version: 10 }),
        generateSummaryWire({ id: "change-9", version: 9 }),
      ])
    );
    mockStaged();
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  test("gives the schema version of the branch and its staged schema, each linked to the Schema migrations tab", async () => {
    // GIVEN
    vi.mocked(hasGlobalPermission).mockResolvedValue(true);

    // WHEN
    const component = await render(<BranchSchemaSummary branchName={BRANCH} />);

    // THEN
    await expect.element(component.getByText("Schema version 00010")).toBeVisible();
    await expect
      .element(component.getByRole("link", { name: "View the schema migrations" }))
      .toHaveAttribute("href", `/branches/${BRANCH}/schema-migrations`);
    await expect
      .element(component.getByText(/^Staged schema:/))
      .toHaveTextContent(`Staged schema: ${STAGED_NAME} · The staged schema is invalid`);
    await expect
      .element(component.getByRole("link", { name: "Review the staged schema" }))
      .toHaveAttribute("href", `/branches/${BRANCH}/schema-migrations?schema_change=staged-1`);
  });

  test("leaves out the staged schema for a user who cannot manage the schema", async () => {
    // GIVEN
    vi.mocked(hasGlobalPermission).mockResolvedValue(false);

    // WHEN
    const component = await render(<BranchSchemaSummary branchName={BRANCH} />);

    // THEN
    await expect.element(component.getByText("Schema version 00010")).toBeVisible();
    expect(component.getByText(/Staged schema/).query()).toBeNull();
    expect(getStagedSchemaChangeFromApi).not.toHaveBeenCalled();
  });

  test("says when the branch has no applied schema change", async () => {
    // GIVEN
    vi.mocked(hasGlobalPermission).mockResolvedValue(true);
    vi.mocked(getSchemaChangesFromApi).mockResolvedValue(generateSchemaChangesApiResult([]));

    // WHEN
    const component = await render(<BranchSchemaSummary branchName={BRANCH} />);

    // THEN
    await expect.element(component.getByText("No schema change on this branch yet")).toBeVisible();
  });
  test("shows no schema row to a viewer who is not logged in, because reading schema changes requires an account", async () => {
    // GIVEN
    vi.mocked(useAuth).mockReturnValue({
      accessToken: null,
      isAuthenticated: false,
      setToken: () => {},
      user: null,
    });

    // WHEN
    const component = await render(<BranchSchemaSummary branchName={BRANCH} />);

    // THEN
    expect(component.container.textContent).toBe("");
    expect(getSchemaChangesFromApi).not.toHaveBeenCalled();
    expect(getStagedSchemaChangeFromApi).not.toHaveBeenCalled();
  });

  test("links the default branch, which has no tabs, to the Schema migrations page", async () => {
    // GIVEN
    vi.mocked(hasGlobalPermission).mockResolvedValue(true);

    // WHEN
    const component = await render(<BranchSchemaSummary branchName="main" />);

    // THEN
    await expect
      .element(component.getByRole("link", { name: "View the schema migrations" }))
      .toHaveAttribute("href", "/schema-migrations");
    await expect
      .element(component.getByRole("link", { name: "Review the staged schema" }))
      .toHaveAttribute("href", "/schema-migrations?schema_change=staged-1");
  });
});
