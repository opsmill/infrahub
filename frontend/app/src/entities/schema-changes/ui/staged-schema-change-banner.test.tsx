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
                    impact: {
                      status: "DONE",
                      calculated_at: "2026-12-15T09:00:00Z",
                      out_of_date: false,
                      schema_error: null,
                      invalid_operations: [],
                      steps: { edges: [{ node: { status: stepStatus } }] },
                    },
                    steps: { edges: [] },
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
    vi.resetAllMocks();
  });

  test("tells a user who can manage the schema that the branch has a staged schema, and links to it", async () => {
    // GIVEN
    mockPermissions(["manage_schema"]);
    mockStaged("WOULD_FAIL");

    // WHEN
    const component = await render(<StagedSchemaChangeBanner />);

    // THEN
    const banner = component.getByRole("status");
    await expect.element(banner).toMatchTextContent(`${BANNER_TEXT} Applying would fail.`);
    const link = banner.getByRole("link", { name: "Review the staged schema" });
    const href = new URL(link.element().getAttribute("href") ?? "", window.location.origin);
    expect(href.pathname).toBe("/schema-changes");
    expect(href.searchParams.get("branch")).toBe("test-branch");
    expect(href.searchParams.get("schema_change")).toBe("staged-1");
  });

  test("says the same words for the state of the staged schema on every page", async () => {
    // GIVEN
    mockPermissions(["manage_schema"]);
    mockStaged("PASSES");

    // WHEN
    const component = await render(<StagedSchemaChangeBanner />);

    // THEN
    await expect
      .element(component.getByRole("status"))
      .toMatchTextContent(`${BANNER_TEXT} Ready to apply.`);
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
