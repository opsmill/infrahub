import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { Provider } from "jotai";
import type React from "react";
import { beforeEach, describe, expect, test, vi } from "vitest";
import { renderHook } from "vitest-browser-react";

import { store } from "@/shared/stores";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import type { BranchListItem } from "@/entities/branches/domain/model/branch";
import { CurrentBranchProvider } from "@/entities/branches/ui/current-branch-provider";
import { CHECK_INSTANCE_KIND } from "@/entities/checks/domain/model/check-definition";
import type { CheckRunPermission } from "@/entities/checks/domain/rules/can-run-check-definitions";
import { useCanRunCheckDefinitions } from "@/entities/checks/ui/hooks/use-can-run-check-definitions";
import { PERMISSION_ALLOW_ALL } from "@/entities/permission/domain/model/permission";
import { getObjectPermissions } from "@/entities/permission/domain/use-cases/get-object-permissions";
import { hasGlobalPermission } from "@/entities/permission/domain/use-cases/has-global-permission";
import { nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { generateBranch } from "../../../../../tests/fake/branch";
import { generateNodeSchema } from "../../../../../tests/fake/schema";

vi.mock("@/entities/authentication/ui/auth-provider");
vi.mock("@/entities/permission/domain/use-cases/get-object-permissions");
vi.mock("@/entities/permission/domain/use-cases/has-global-permission");

const renderOnBranch = async (
  branch: BranchListItem,
  queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
) => {
  const wrapper = ({ children }: { children: React.ReactNode }) => (
    <Provider store={store}>
      <QueryClientProvider client={queryClient}>
        <CurrentBranchProvider value={{ currentBranch: branch, setCurrentBranch: () => {} }}>
          {children}
        </CurrentBranchProvider>
      </QueryClientProvider>
    </Provider>
  );

  const renders: CheckRunPermission[] = [];
  const rendered = await renderHook(
    () => {
      const permission = useCanRunCheckDefinitions();
      renders.push(permission);
      return permission;
    },
    { wrapper }
  );

  return { ...rendered, renders };
};

describe("useCanRunCheckDefinitions", () => {
  beforeEach(() => {
    store.set(nodeSchemasAtom, [generateNodeSchema({ kind: CHECK_INSTANCE_KIND })]);
    vi.mocked(useAuth).mockReturnValue({ isAuthenticated: true } as ReturnType<typeof useAuth>);
    vi.mocked(getObjectPermissions).mockReset();
    vi.mocked(getObjectPermissions).mockResolvedValue(PERMISSION_ALLOW_ALL);
    vi.mocked(hasGlobalPermission).mockReset();
    vi.mocked(hasGlobalPermission).mockResolvedValue(true);
  });

  test("does not request the Check Instance permission for a signed-out user", async () => {
    // GIVEN
    vi.mocked(useAuth).mockReturnValue({ isAuthenticated: false } as ReturnType<typeof useAuth>);

    // WHEN
    const { result } = await renderOnBranch(generateBranch());

    // THEN
    expect(result.current).toEqual({ isAllowed: false, message: "Sign in to run checks" });
    expect(getObjectPermissions).not.toHaveBeenCalled();
  });

  test("allows the run when the Check Instance permission request fails", async () => {
    // GIVEN
    vi.mocked(getObjectPermissions).mockRejectedValue(new Error("Network error"));

    // WHEN
    const { result } = await renderOnBranch(generateBranch());

    // THEN
    await expect.poll(() => result.current).toEqual({ isAllowed: true });
  });

  test("allows the run on the default branch when the edit-default-branch permission request fails", async () => {
    // GIVEN
    vi.mocked(hasGlobalPermission).mockRejectedValue(new Error("Network error"));

    // WHEN
    const { result } = await renderOnBranch(generateBranch({ name: "main", is_default: true }));

    // THEN
    await expect.poll(() => result.current).toEqual({ isAllowed: true });
  });

  test("keeps a loaded Check Instance denial when a later refetch fails", async () => {
    // GIVEN
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    vi.mocked(getObjectPermissions).mockResolvedValue({
      ...PERMISSION_ALLOW_ALL,
      create: { isAllowed: false, message: "Denied", reason: "DENY" },
      update: { isAllowed: false, message: "Denied", reason: "DENY" },
    });
    const { result, renders } = await renderOnBranch(generateBranch(), queryClient);
    await expect
      .poll(() => result.current)
      .toEqual({
        isAllowed: false,
        message: "You need permission to create and update Check Instance objects to run checks",
      });

    // WHEN
    const rendersBeforeRefetch = renders.length;
    vi.mocked(getObjectPermissions).mockRejectedValue(new Error("Network error"));
    await queryClient.refetchQueries();

    // THEN
    await expect.poll(() => renders.length).toBeGreaterThan(rendersBeforeRefetch);
    expect(result.current).toEqual({
      isAllowed: false,
      message: "You need permission to create and update Check Instance objects to run checks",
    });
  });

  test("keeps a loaded edit-default-branch denial when a later refetch fails", async () => {
    // GIVEN
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    vi.mocked(hasGlobalPermission).mockResolvedValue(false);
    const { result, renders } = await renderOnBranch(
      generateBranch({ name: "main", is_default: true }),
      queryClient
    );
    await expect
      .poll(() => result.current)
      .toEqual({
        isAllowed: false,
        message: "You need permission to edit the default branch to run checks on it",
      });

    // WHEN
    const rendersBeforeRefetch = renders.length;
    vi.mocked(hasGlobalPermission).mockRejectedValue(new Error("Network error"));
    await queryClient.refetchQueries();

    // THEN
    await expect.poll(() => renders.length).toBeGreaterThan(rendersBeforeRefetch);
    expect(result.current).toEqual({
      isAllowed: false,
      message: "You need permission to edit the default branch to run checks on it",
    });
  });

  test("keeps the merged-branch denial when the Check Instance permission request fails", async () => {
    // GIVEN
    vi.mocked(getObjectPermissions).mockRejectedValue(new Error("Network error"));

    // WHEN
    const { result } = await renderOnBranch(generateBranch({ status: "MERGED" }));

    // THEN
    await expect
      .poll(() => result.current)
      .toEqual({ isAllowed: false, message: "Cannot edit objects on a merged branch" });
  });

  test("sends no permission request on a branch whose schema has no Check Instance kind", async () => {
    // GIVEN
    store.set(nodeSchemasAtom, [generateNodeSchema({ kind: "InfraDevice" })]);

    // WHEN
    const { result } = await renderOnBranch(generateBranch({ name: "main", is_default: true }));

    // THEN
    expect(result.current).toEqual({
      isAllowed: false,
      message:
        "Rebase this branch to bring it up to date with the default branch, then run checks.",
    });
    expect(getObjectPermissions).not.toHaveBeenCalled();
    expect(hasGlobalPermission).not.toHaveBeenCalled();
  });

  test("sends no permission request while the branch schema loads", async () => {
    // GIVEN
    store.set(nodeSchemasAtom, []);

    // WHEN
    const { result } = await renderOnBranch(generateBranch());

    // THEN
    expect(result.current).toEqual({ isAllowed: false, message: "Loading permissions..." });
    expect(getObjectPermissions).not.toHaveBeenCalled();
  });
});
