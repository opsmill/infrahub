import type { ReactElement } from "react";
import { toast } from "react-toastify";
import { beforeEach, describe, expect, test, vi } from "vitest";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { useGetBranchActionState } from "@/entities/branches/ui/queries/get-branch-action-state.query";
import { useRebaseBranch } from "@/entities/branches/ui/queries/rebase-branch.mutation";

import { render } from "../../../../tests/components/render";
import { generateBranch } from "../../../../tests/fake/branch";
import { BranchRebaseButton } from "./branch-rebase-button";

vi.mock("react-toastify", async (importOriginal) => ({
  ...(await importOriginal<typeof import("react-toastify")>()),
  toast: vi.fn(),
}));
vi.mock("@/entities/authentication/ui/auth-provider");
vi.mock("@/entities/branches/ui/hooks/use-refresh-branch-git-status-on-task-end");
vi.mock("@/entities/branches/ui/queries/get-branch-action-state.query");
vi.mock("@/entities/branches/ui/queries/rebase-branch.mutation");

describe("BranchRebaseButton", () => {
  const branch = generateBranch({ name: "feature", is_default: false });

  beforeEach(() => {
    vi.clearAllMocks();
    vi.spyOn(console, "error").mockImplementation(() => {});
    vi.mocked(useAuth).mockReturnValue({
      isAuthenticated: true,
    } as ReturnType<typeof useAuth>);
    vi.mocked(useGetBranchActionState).mockReturnValue({
      isPending: false,
      data: { ongoingTaskCount: 0 },
      refetch: vi.fn(),
    } as unknown as ReturnType<typeof useGetBranchActionState>);
  });

  test("displays the server error message when rebasing fails", async () => {
    const mutate = vi.fn((_params, options) => {
      options?.onError?.(new Error("You are not allowed to rebase a branch"));
    });
    vi.mocked(useRebaseBranch).mockReturnValue({
      mutate,
      data: undefined,
    } as unknown as ReturnType<typeof useRebaseBranch>);

    const component = await render(<BranchRebaseButton branch={branch} />);
    await component.getByRole("button", { name: "Rebase" }).click();

    expect(toast).toHaveBeenCalledTimes(1);
    const alertElement = vi.mocked(toast).mock.calls[0]?.[0] as ReactElement<{ message: string }>;
    expect(alertElement.props.message).toBe("You are not allowed to rebase a branch");
  });

  test("falls back to generic error message when error has no message", async () => {
    const mutate = vi.fn((_params, options) => {
      options?.onError?.(Object.assign(new Error("placeholder"), { message: "" }));
    });
    vi.mocked(useRebaseBranch).mockReturnValue({
      mutate,
      data: undefined,
    } as unknown as ReturnType<typeof useRebaseBranch>);

    const component = await render(<BranchRebaseButton branch={branch} />);
    await component.getByRole("button", { name: "Rebase" }).click();

    expect(toast).toHaveBeenCalledTimes(1);
    const alertElement = vi.mocked(toast).mock.calls[0]?.[0] as ReactElement<{ message: string }>;
    expect(alertElement.props.message).toBe("An error occurred while rebasing the branch");
  });
});
