import { Button } from "@infrahub/ui";
import { XIcon } from "lucide-react";
import { useState } from "react";

import { Icon } from "@/shared/components/display/icon";
import { classNames } from "@/shared/utils/common";

import type { BranchListItem } from "@/entities/branches/domain/model/branch";
import { useNavigateAfterBranchRemoval } from "@/entities/branches/ui/hooks/use-navigate-after-branch-removal";
import { DELETE_BRANCH_SCOPE, ModalDeleteBranch } from "@/entities/branches/ui/modal-delete-branch";
import { useDeleteBranchesMutation } from "@/entities/branches/ui/queries/delete-branches.mutation";
import { toastDeletionFailures } from "@/entities/branches/ui/toast-deletion-failures";
import { ToolbarDivider } from "@/entities/nodes/object/ui/object-table/toolbar/toolbar-divider";

export interface BranchesToolbarProps {
  selectedBranches: Array<BranchListItem>;
  onClose: () => void;
}

export function BranchesToolbar({ selectedBranches, onClose }: BranchesToolbarProps) {
  const [showDeleteModal, setShowDeleteModal] = useState(false);
  const { leaveDeletedBranch } = useNavigateAfterBranchRemoval();
  const { mutateAsync: deleteBranches, isPending: isDeleting } = useDeleteBranchesMutation({
    leaveDeletedBranch,
  });

  const deletableBranches = selectedBranches.filter((branch) => !branch.is_default);

  const handleDelete = async (deleteFromGit: boolean) => {
    const branchNames = deletableBranches.map((branch) => branch.name);

    await deleteBranches({ names: branchNames, deleteFromGit }).then(
      ({ failed }) => toastDeletionFailures(failed),
      () => toastDeletionFailures(branchNames.map((name) => ({ name, reason: null })))
    );

    setShowDeleteModal(false);
    onClose();
  };

  return (
    <>
      <div
        role="toolbar"
        className={classNames(
          "fixed bottom-10 left-1/2 z-10 -translate-x-1/2 whitespace-nowrap",
          "text rounded-xl border border-border-strong px-1.5 text-sm shadow-lg backdrop-blur-lg",
          "fade-in-0 zoom-in-95 slide-in-from-bottom-1/2 animate-in",
          "flex items-center gap-1.5 outline-none"
        )}
        data-testid="branches-toolbar"
      >
        <Button variant="ghost" size="xs" onPress={onClose}>
          <span>{selectedBranches.length} selected</span>
          <XIcon className="size-3.5" />
        </Button>

        <ToolbarDivider />

        <Button
          variant="danger-outline"
          size="xs"
          isDisabled={deletableBranches.length === 0}
          onPress={() => setShowDeleteModal(true)}
        >
          <Icon icon="mdi:delete-outline" className="text-sm" />
          Delete
        </Button>
      </div>

      <ModalDeleteBranch
        branches={deletableBranches}
        onDelete={async (scope) => {
          await handleDelete(scope === DELETE_BRANCH_SCOPE.LOCAL_AND_REMOTE);
        }}
        isOpen={showDeleteModal}
        onOpenChange={setShowDeleteModal}
        isLoading={isDeleting}
      />
    </>
  );
}
