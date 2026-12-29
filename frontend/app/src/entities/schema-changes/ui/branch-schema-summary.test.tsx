import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { useDefaultBranch } from "@/entities/branches/ui/hooks/use-default-branch";
import { hasGlobalPermission } from "@/entities/permission/domain/use-cases/has-global-permission";
import { getBranchSchemaVersionFromApi } from "@/entities/schema-changes/api/get-branch-schema-version-from-api";
import { getStagedSchemaChangeFromApi } from "@/entities/schema-changes/api/get-staged-schema-change-from-api";

import { render } from "../../../../tests/components/render";
import { generateBranch } from "../../../../tests/fake/branch";
import { BranchSchemaSummary } from "./branch-schema-summary";

vi.mock("@/entities/authentication/ui/auth-provider");
vi.mock("@/entities/branches/ui/hooks/use-default-branch");
vi.mock("@/entities/permission/domain/use-cases/has-global-permission");
vi.mock("@/entities/schema-changes/api/get-branch-schema-version-from-api");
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
    vi.mocked(getBranchSchemaVersionFromApi).mockResolvedValue({
      data: { InfrahubSchemaChange: { edges: [{ node: { version: 10 } }] } },
    });
    mockStaged();
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  test("does not keep a cached staged verdict after a failed refresh", async () => {
    vi.mocked(hasGlobalPermission).mockResolvedValue(true);
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const component = await render(
      <QueryClientProvider client={client}>
        <BranchSchemaSummary branchName={BRANCH} />
      </QueryClientProvider>
    );
    const verdict = component.getByText("The staged schema is invalid");
    await expect.element(verdict).toBeVisible();
    vi.mocked(getStagedSchemaChangeFromApi).mockRejectedValue(new Error("Unavailable"));
    await client.invalidateQueries();
    await expect.element(component.getByText(/Could not verify the staged schema/)).toBeVisible();
    expect(verdict.query()).toBeNull();
    await expect
      .element(component.getByRole("link", { name: "Review the staged schema" }))
      .toBeVisible();
  });

  test("gives the schema version of the branch and its staged schema, linking to history and staged details", async () => {
    // GIVEN
    vi.mocked(hasGlobalPermission).mockResolvedValue(true);

    // WHEN
    const component = await render(<BranchSchemaSummary branchName={BRANCH} />);

    // THEN
    await expect.element(component.getByText("Schema revision 00010")).toBeVisible();
    await expect
      .element(component.getByRole("link", { name: "View Schema Migrations" }))
      .toHaveAttribute("href", `/branches/${BRANCH}/schema-migrations`);
    await expect
      .element(component.getByText(/^Staged schema:/))
      .toHaveTextContent(`Staged schema: ${STAGED_NAME} · The staged schema is invalid`);
    await expect
      .element(component.getByRole("link", { name: "Review the staged schema" }))
      .toHaveAttribute("href", `/staged-schema?branch=${BRANCH}`);
  });

  test("leaves out the staged schema for a user who cannot manage the schema", async () => {
    // GIVEN
    vi.mocked(hasGlobalPermission).mockResolvedValue(false);

    // WHEN
    const component = await render(<BranchSchemaSummary branchName={BRANCH} />);

    // THEN
    await expect.element(component.getByText("Schema revision 00010")).toBeVisible();
    expect(component.getByText(/Staged schema/).query()).toBeNull();
    expect(getStagedSchemaChangeFromApi).not.toHaveBeenCalled();
  });

  test("says when the branch has no applied schema change", async () => {
    // GIVEN
    vi.mocked(hasGlobalPermission).mockResolvedValue(true);
    vi.mocked(getBranchSchemaVersionFromApi).mockResolvedValue({
      data: { InfrahubSchemaChange: { edges: [] } },
    });

    // WHEN
    const component = await render(<BranchSchemaSummary branchName={BRANCH} />);

    // THEN
    await expect
      .element(component.getByText("No schema revision on this branch yet"))
      .toBeVisible();
  });
  test("shows no schema row to a viewer who is not logged in, because reading schema changes requires an account", async () => {
    // GIVEN
    vi.mocked(useAuth).mockReturnValue({
      accessToken: "",
      isAuthenticated: false,
      setToken: () => {},
      user: null,
    });

    // WHEN
    const component = await render(<BranchSchemaSummary branchName={BRANCH} />);

    // THEN
    expect(component.container.textContent).toBe("");
    expect(getBranchSchemaVersionFromApi).not.toHaveBeenCalled();
    expect(getStagedSchemaChangeFromApi).not.toHaveBeenCalled();
  });

  test("links the default branch, which has no tabs, to the Schema Migrations page", async () => {
    // GIVEN
    vi.mocked(hasGlobalPermission).mockResolvedValue(true);

    // WHEN
    const component = await render(<BranchSchemaSummary branchName="main" />);

    // THEN
    await expect
      .element(component.getByRole("link", { name: "View Schema Migrations" }))
      .toHaveAttribute("href", "/schema-migrations");
    await expect
      .element(component.getByRole("link", { name: "Review the staged schema" }))
      .toHaveAttribute("href", "/staged-schema");
  });
});
