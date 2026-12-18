import type { ReactElement } from "react";
import { toast } from "react-toastify";
import { beforeEach, describe, expect, test, vi } from "vitest";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { useNavigateAfterBranchRemoval } from "@/entities/branches/ui/hooks/use-navigate-after-branch-removal";
import { useGetBranchActionState } from "@/entities/branches/ui/queries/get-branch-action-state.query";
import { useMergeBranch } from "@/entities/branches/ui/queries/merge-branch.mutation";
import { useConfig } from "@/entities/config/ui/config-provider";

import { render } from "../../../../tests/components/render";
import { generateBranch } from "../../../../tests/fake/branch";
import { BranchMergeButton } from "./branch-merge-button";

vi.mock("react-toastify", async (importOriginal) => ({
  ...(await importOriginal<typeof import("react-toastify")>()),
  toast: vi.fn(),
}));
vi.mock("@/entities/authentication/ui/auth-provider");
vi.mock("@/entities/branches/ui/hooks/use-navigate-after-branch-removal");
vi.mock("@/entities/branches/ui/hooks/use-refresh-branch-git-status-on-task-end");
vi.mock("@/entities/branches/ui/queries/get-branch-action-state.query");
vi.mock("@/entities/branches/ui/queries/merge-branch.mutation");
vi.mock("@/entities/config/ui/config-provider");

describe("BranchMergeButton", () => {
  const branch = generateBranch({ name: "feature", is_default: false });

  beforeEach(() => {
    vi.clearAllMocks();
    vi.spyOn(console, "error").mockImplementation(() => {});
    vi.mocked(useAuth).mockReturnValue({
      isAuthenticated: true,
    } as ReturnType<typeof useAuth>);
    vi.mocked(useConfig).mockReturnValue({
      main: { delete_branch_after_merge: false },
    } as ReturnType<typeof useConfig>);
    vi.mocked(useNavigateAfterBranchRemoval).mockReturnValue({
      navigateToPage: vi.fn(),
    } as unknown as ReturnType<typeof useNavigateAfterBranchRemoval>);
    vi.mocked(useGetBranchActionState).mockReturnValue({
      isPending: false,
      data: { ongoingTaskCount: 0 },
    } as unknown as ReturnType<typeof useGetBranchActionState>);
  });

  test("displays the server error message when merging fails", async () => {
    vi.mocked(useMergeBranch).mockReturnValue({
      mutateAsync: vi.fn().mockRejectedValue(new Error("You are not allowed to merge a branch")),
      data: undefined,
    } as unknown as ReturnType<typeof useMergeBranch>);

    const component = await render(<BranchMergeButton branch={branch} />);
    await component.getByRole("button", { name: "Merge" }).click();

    expect(toast).toHaveBeenCalledTimes(1);
    const alertElement = vi.mocked(toast).mock.calls[0]?.[0] as ReactElement<{ message: string }>;
    expect(alertElement.props.message).toBe("You are not allowed to merge a branch");
  });

  test("falls back to generic error message when error has no message", async () => {
    vi.mocked(useMergeBranch).mockReturnValue({
      mutateAsync: vi
        .fn()
        .mockRejectedValue(Object.assign(new Error("placeholder"), { message: "" })),
      data: undefined,
    } as unknown as ReturnType<typeof useMergeBranch>);

    const component = await render(<BranchMergeButton branch={branch} />);
    await component.getByRole("button", { name: "Merge" }).click();

    expect(toast).toHaveBeenCalledTimes(1);
    const alertElement = vi.mocked(toast).mock.calls[0]?.[0] as ReactElement<{ message: string }>;
    expect(alertElement.props.message).toBe("An error occurred while merging the branch");
  });
});
