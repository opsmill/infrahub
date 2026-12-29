import { describe, expect, test, vi } from "vitest";

import { deleteBranches } from "@/entities/branches/domain/use-cases/delete-branches";
import { BranchDeleteButton } from "@/entities/branches/ui/branch-delete-button";
import { useObjectsCount } from "@/entities/nodes/object/ui/queries/get-objects-count.query";

import { render } from "../../../../tests/components/render";
import { generateBranch } from "../../../../tests/fake/branch";
import { DELETE_BRANCH_SCOPE, ModalDeleteBranch } from "./modal-delete-branch";

vi.mock("@/entities/authentication/ui/auth-provider", () => ({
  useAuth: () => ({ isAuthenticated: true }),
}));
vi.mock("@/entities/branches/domain/use-cases/delete-branches");
vi.mock("@/entities/nodes/object/ui/queries/get-objects-count.query");

describe("ModalDeleteBranch", () => {
  const useObjectsCountMock = vi.mocked(useObjectsCount);
  const defaultProps = {
    isOpen: true,
    onOpenChange: vi.fn(),
    onDelete: vi.fn(),
    isLoading: false,
  };

  test("shows scope choice when branch has sync_with_git and repositories exist", async () => {
    // GIVEN
    useObjectsCountMock.mockReturnValue({ data: 1, isLoading: false } as ReturnType<
      typeof useObjectsCount
    >);
    const branches = [{ name: "feature-1", sync_with_git: true }];

    // WHEN
    const component = await render(<ModalDeleteBranch {...defaultProps} branches={branches} />);

    // THEN
    await expect
      .element(component.getByRole("radiogroup", { name: "Deletion scope" }))
      .toBeVisible();
  });

  test("does not show scope choice when branch has no sync_with_git", async () => {
    // GIVEN
    useObjectsCountMock.mockReturnValue({ data: 0, isLoading: false } as ReturnType<
      typeof useObjectsCount
    >);
    const branches = [{ name: "feature-1", sync_with_git: false }];

    // WHEN
    const component = await render(<ModalDeleteBranch {...defaultProps} branches={branches} />);

    // THEN
    expect(component.getByRole("radiogroup", { name: "Deletion scope" }).query()).toBeNull();
  });

  test("defaults to LOCAL scope when modal opens", async () => {
    // GIVEN
    useObjectsCountMock.mockReturnValue({ data: 1, isLoading: false } as ReturnType<
      typeof useObjectsCount
    >);
    const branches = [{ name: "feature-1", sync_with_git: true }];

    // WHEN
    const component = await render(<ModalDeleteBranch {...defaultProps} branches={branches} />);

    // THEN
    const localRadio = component.getByRole("radio", { name: /Local only/i });
    await expect.element(localRadio).toBeChecked();
  });

  test("calls onDelete with LOCAL scope when clicking Delete with default selection", async () => {
    // GIVEN
    useObjectsCountMock.mockReturnValue({ data: 1, isLoading: false } as ReturnType<
      typeof useObjectsCount
    >);
    const onDelete = vi.fn();
    const branches = [{ name: "feature-1", sync_with_git: true }];

    // WHEN
    const component = await render(
      <ModalDeleteBranch {...defaultProps} branches={branches} onDelete={onDelete} />
    );
    await component.getByTestId("modal-delete-confirm").click();

    // THEN
    expect(onDelete).toHaveBeenCalledWith(DELETE_BRANCH_SCOPE.LOCAL);
  });

  test("calls onDelete with LOCAL_AND_REMOTE scope after selecting that option", async () => {
    // GIVEN
    useObjectsCountMock.mockReturnValue({ data: 1, isLoading: false } as ReturnType<
      typeof useObjectsCount
    >);
    const onDelete = vi.fn();
    const branches = [{ name: "feature-1", sync_with_git: true }];

    // WHEN
    const component = await render(
      <ModalDeleteBranch {...defaultProps} branches={branches} onDelete={onDelete} />
    );
    await component.getByText("Local and remote").click();
    await component.getByTestId("modal-delete-confirm").click();

    // THEN
    expect(onDelete).toHaveBeenCalledWith(DELETE_BRANCH_SCOPE.LOCAL_AND_REMOTE);
  });

  test("shows scope choice for mixed branches and handles both scope selections", async () => {
    // GIVEN
    useObjectsCountMock.mockReturnValue({ data: 1, isLoading: false } as ReturnType<
      typeof useObjectsCount
    >);
    const onDelete = vi.fn();
    const branches = [
      { name: "feature-1", sync_with_git: true },
      { name: "feature-2", sync_with_git: false },
    ];

    // WHEN
    const component = await render(
      <ModalDeleteBranch {...defaultProps} branches={branches} onDelete={onDelete} />
    );

    // THEN - radiogroup is visible and default is LOCAL
    await expect
      .element(component.getByRole("radiogroup", { name: "Deletion scope" }))
      .toBeVisible();
    await expect.element(component.getByRole("radio", { name: /Local only/i })).toBeChecked();

    // Confirm with default LOCAL selection
    await component.getByTestId("modal-delete-confirm").click();
    expect(onDelete).toHaveBeenCalledWith(DELETE_BRANCH_SCOPE.LOCAL);

    // Select "Local and remote" and confirm
    onDelete.mockClear();
    await component.getByText("Local and remote").click();
    await component.getByTestId("modal-delete-confirm").click();
    expect(onDelete).toHaveBeenCalledWith(DELETE_BRANCH_SCOPE.LOCAL_AND_REMOTE);
  });

  test("selects the local scope again once the dialog was closed by its owner", async () => {
    // GIVEN
    useObjectsCountMock.mockReturnValue({ data: 1, isLoading: false } as ReturnType<
      typeof useObjectsCount
    >);
    const branches = [{ name: "feature-1", sync_with_git: true }];
    const component = await render(<ModalDeleteBranch {...defaultProps} branches={branches} />);
    await component.getByText("Local and remote").click();
    await component.rerender(
      <ModalDeleteBranch {...defaultProps} branches={branches} isOpen={false} />
    );

    // WHEN
    await component.rerender(<ModalDeleteBranch {...defaultProps} branches={branches} />);

    // THEN
    await expect.element(component.getByRole("radio", { name: /Local only/i })).toBeChecked();
  });

  test("calls onDelete with LOCAL scope directly when showScopeChoice is false", async () => {
    // GIVEN
    useObjectsCountMock.mockReturnValue({ data: 0, isLoading: false } as ReturnType<
      typeof useObjectsCount
    >);
    const onDelete = vi.fn();
    const branches = [{ name: "feature-1", sync_with_git: false }];

    // WHEN
    const component = await render(
      <ModalDeleteBranch {...defaultProps} branches={branches} onDelete={onDelete} />
    );
    await component.getByTestId("modal-delete-confirm").click();

    // THEN
    expect(onDelete).toHaveBeenCalledWith(DELETE_BRANCH_SCOPE.LOCAL);
  });

  test("resets to local deletion after the caller closes and reopens the dialog", async () => {
    useObjectsCountMock.mockReturnValue({ data: 1, isLoading: false } as ReturnType<
      typeof useObjectsCount
    >);
    const props = {
      ...defaultProps,
      branches: [{ name: "work", sync_with_git: true }],
      onDelete: vi.fn(),
    };
    const component = await render(<ModalDeleteBranch {...props} />);
    await component.getByText("Local and remote").click();
    await component.getByTestId("modal-delete-confirm").click();
    expect(props.onDelete).toHaveBeenLastCalledWith(DELETE_BRANCH_SCOPE.LOCAL_AND_REMOTE);

    await component.rerender(<ModalDeleteBranch {...props} isOpen={false} />);
    await component.rerender(<ModalDeleteBranch {...props} />);

    await expect.element(component.getByRole("radio", { name: /Local only/i })).toBeChecked();
    await component.getByTestId("modal-delete-confirm").click();
    expect(props.onDelete).toHaveBeenLastCalledWith(DELETE_BRANCH_SCOPE.LOCAL);
  });
});

test("the branch detail button submits the Git choice and stays on the page if deletion fails", async () => {
  const initialUrl = window.location.href;
  const source = "/branches/work?branch=work";
  try {
    window.history.replaceState(null, "", source);
    vi.mocked(useObjectsCount).mockReturnValue({ data: 1, isLoading: false } as ReturnType<
      typeof useObjectsCount
    >);
    vi.mocked(deleteBranches).mockResolvedValue({
      accepted: [],
      refused: [{ name: "work", reason: null }],
    });
    const branch = generateBranch({ name: "work", sync_with_git: true });
    const page = await render(<BranchDeleteButton branch={branch} />);

    await page.getByRole("button", { name: "Delete" }).click();
    await page.getByText("Local and remote").click();
    await page.getByTestId("modal-delete-confirm").click();

    await expect.element(page.getByText("Failed to delete branch: work")).toBeVisible();
    expect(vi.mocked(deleteBranches).mock.calls[0]?.[0]).toEqual({
      branches: [branch],
      deleteFromGit: true,
    });
    await expect.element(page.getByRole("dialog")).not.toBeInTheDocument();
    expect(window.location.pathname + window.location.search).toBe(source);
  } finally {
    vi.mocked(deleteBranches).mockReset();
    window.history.replaceState(null, "", initialUrl);
  }
});
