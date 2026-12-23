import { Card } from "@infrahub/ui";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { useDefaultBranch } from "@/entities/branches/ui/hooks/use-default-branch";
import { hasGlobalPermission } from "@/entities/permission/domain/use-cases/has-global-permission";
import { getStagedSchemaChangeFromApi } from "@/entities/schema-changes/api/get-staged-schema-change-from-api";

import { render } from "../../../../tests/components/render";
import { generateBranch } from "../../../../tests/fake/branch";
import { StagedSchemaChangeBanner } from "./staged-schema-change-banner";

vi.mock("@/entities/authentication/ui/auth-provider");
vi.mock("@/entities/branches/ui/hooks/use-default-branch");
vi.mock("@/entities/permission/domain/use-cases/has-global-permission");
vi.mock("@/entities/schema-changes/api/get-staged-schema-change-from-api");

const stagedApiMock = vi.mocked(getStagedSchemaChangeFromApi);

function mockStaged(stepStatus: "PASSES" | "WOULD_FAIL" | null) {
  stagedApiMock.mockResolvedValue({
    data: {
      InfrahubSchemaChange: {
        edges:
          stepStatus === null
            ? []
            : [
                {
                  node: {
                    id: "staged-1",
                    name: "locationsite_shortname_update",
                    impact: {
                      status: "DONE",
                      calculated_at: "2026-12-15T09:00:00Z",
                      out_of_date: false,
                      schema_error: null,
                      invalid_operations: [],
                      steps: { edges: [{ node: { status: stepStatus } }] },
                    },
                    steps: { count: 0, edges: [] },
                  },
                },
              ],
      },
    },
  });
}

function mockPermissions(granted: string[]) {
  vi.mocked(hasGlobalPermission).mockImplementation(async (action) => granted.includes(action));
}

const BANNER_TEXT = "The branch test-branch has a staged schema.";

describe("StagedSchemaChangeBanner", () => {
  const initialPath = window.location.pathname;
  beforeEach(() => {
    vi.mocked(useAuth).mockReturnValue({
      accessToken: "token",
      isAuthenticated: true,
      setToken: () => {},
      user: { id: "user-1" },
    });
    vi.mocked(useDefaultBranch).mockReturnValue(generateBranch({ name: "main", is_default: true }));
  });

  afterEach(() => {
    vi.clearAllMocks();
    window.history.replaceState(null, "", initialPath);
  });

  test("tells a user who can manage the schema that the branch has a staged schema, and links to it", async () => {
    // GIVEN
    mockPermissions(["manage_schema"]);
    mockStaged("WOULD_FAIL");

    // WHEN
    const component = await render(
      <>
        <Card variant="secondary" data-testid="header" />
        <StagedSchemaChangeBanner />
      </>
    );

    // THEN
    const banner = component.getByRole("status");
    await expect.element(banner).toMatchTextContent(BANNER_TEXT);
    await expect.element(banner).toHaveClass("bg-info-surface");
    expect(getComputedStyle(banner.element()).borderRadius).toBe(
      getComputedStyle(component.getByTestId("header").element()).borderRadius
    );
    const link = banner.getByRole("link", { name: "Review the staged schema" });
    const href = new URL(link.element().getAttribute("href") ?? "", window.location.origin);
    expect(href.pathname).toBe("/staged-schema");
    expect(href.searchParams.get("branch")).toBe("test-branch");
    expect(href.searchParams.get("schema_change")).toBeNull();
  });

  test.each(["/staged-schema", "/schema-migrations", "/branches/test-branch/schema-migrations"])(
    "does not duplicate the staged notice on %s",
    async (path) => {
      window.history.replaceState(null, "", path + "?branch=test-branch");
      mockPermissions(["manage_schema"]);
      mockStaged("PASSES");
      const component = await render(<StagedSchemaChangeBanner />);
      expect(component.getByRole("status").elements()).toHaveLength(0);
      expect(stagedApiMock).not.toHaveBeenCalled();
    }
  );

  test("says only that a schema is staged, whatever its impact", async () => {
    // GIVEN
    mockPermissions(["manage_schema"]);
    mockStaged("PASSES");

    // WHEN
    const component = await render(<StagedSchemaChangeBanner />);

    // THEN
    await expect.element(component.getByRole("status")).toMatchTextContent(BANNER_TEXT);
  });

  test("shows nothing when the branch stages no schema", async () => {
    // GIVEN
    mockPermissions(["manage_schema"]);
    mockStaged(null);

    // WHEN
    const component = await render(<StagedSchemaChangeBanner />);

    // THEN
    await expect.poll(() => stagedApiMock).toHaveBeenCalled();
    await expect.element(component.getByText(BANNER_TEXT)).not.toBeInTheDocument();
  });

  test("shows nothing to a user who cannot manage the schema, without reading the staged schema", async () => {
    // GIVEN
    mockPermissions([]);
    mockStaged("PASSES");

    // WHEN
    const component = await render(<StagedSchemaChangeBanner />);

    // THEN
    await expect.poll(() => vi.mocked(hasGlobalPermission)).toHaveBeenCalledWith("manage_schema");
    await expect.element(component.getByText(BANNER_TEXT)).not.toBeInTheDocument();
    expect(stagedApiMock).not.toHaveBeenCalled();
  });
});
