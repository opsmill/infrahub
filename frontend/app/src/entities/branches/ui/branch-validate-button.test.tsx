import type { ReactElement } from "react";
import { toast } from "react-toastify";
import { beforeEach, describe, expect, test, vi } from "vitest";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { useGetBranchActionState } from "@/entities/branches/ui/queries/get-branch-action-state.query";
import { useValidateBranch } from "@/entities/branches/ui/queries/validate-branch.mutation";

import { render } from "../../../../tests/components/render";
import { generateBranch } from "../../../../tests/fake/branch";
import { BranchValidateButton } from "./branch-validate-button";

vi.mock("react-toastify", async (importOriginal) => ({
  ...(await importOriginal<typeof import("react-toastify")>()),
  toast: vi.fn(),
}));
vi.mock("@/entities/authentication/ui/auth-provider");
vi.mock("@/entities/branches/ui/queries/get-branch-action-state.query");
vi.mock("@/entities/branches/ui/queries/validate-branch.mutation");

describe("BranchValidateButton", () => {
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
    } as unknown as ReturnType<typeof useGetBranchActionState>);
  });

  test("displays the server error message when validating fails", async () => {
    vi.mocked(useValidateBranch).mockReturnValue({
      mutateAsync: vi.fn().mockRejectedValue(new Error("You are not allowed to validate a branch")),
    } as unknown as ReturnType<typeof useValidateBranch>);

    const component = await render(<BranchValidateButton branch={branch} />);
    await component.getByRole("button", { name: "Validate" }).click();

    expect(toast).toHaveBeenCalledTimes(1);
    const alertElement = vi.mocked(toast).mock.calls[0]?.[0] as ReactElement<{ message: string }>;
    expect(alertElement.props.message).toBe("You are not allowed to validate a branch");
  });

  test("falls back to generic error message when error has no message", async () => {
    vi.mocked(useValidateBranch).mockReturnValue({
      mutateAsync: vi
        .fn()
        .mockRejectedValue(Object.assign(new Error("placeholder"), { message: "" })),
    } as unknown as ReturnType<typeof useValidateBranch>);

    const component = await render(<BranchValidateButton branch={branch} />);
    await component.getByRole("button", { name: "Validate" }).click();

    expect(toast).toHaveBeenCalledTimes(1);
    const alertElement = vi.mocked(toast).mock.calls[0]?.[0] as ReactElement<{ message: string }>;
    expect(alertElement.props.message).toBe("An error occurred while validating the branch");
  });
});
