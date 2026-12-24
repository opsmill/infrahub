import { Button } from "@infrahub/ui";
import { useState } from "react";
import { toast } from "react-toastify";

import { Icon } from "@/shared/components/display/icon";
import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import type { BranchDetail } from "@/entities/branches/domain/model/branch";
import { useNavigateAfterBranchRemoval } from "@/entities/branches/ui/hooks/use-navigate-after-branch-removal";
import { DELETE_BRANCH_SCOPE, ModalDeleteBranch } from "@/entities/branches/ui/modal-delete-branch";
import { useDeleteBranchMutation } from "@/entities/branches/ui/queries/delete-branch.mutation";

type BranchDeleteButtonProps = {
  branch: BranchDetail;
};

export const BranchDeleteButton = ({ branch }: BranchDeleteButtonProps) => {
  const { isAuthenticated } = useAuth();
  const [displayModal, setDisplayModal] = useState(false);
  const { navigateToPage } = useNavigateAfterBranchRemoval();
  const { mutateAsync: deleteBranch, isPending: isDeleting } = useDeleteBranchMutation({
    leaveDeletedBranch: (branchName) => navigateToPage("/branches", branchName),
  });

  const isDisabled = !isAuthenticated || !!branch.is_default || isDeleting;

  const handleDelete = async (deleteFromGit: boolean) => {
    await deleteBranch({ name: branch.name, deleteFromGit }).catch((error: Error) => {
      toast(<Alert type={ALERT_TYPES.ERROR} message={error.message} />);
    });
    setDisplayModal(false);
  };

  return (
    <>
      <Button isDisabled={isDisabled} onPress={() => setDisplayModal(true)} variant="danger">
        Delete
        <Icon icon="mdi:delete-outline" className="text-base" aria-hidden="true" />
      </Button>

      <ModalDeleteBranch
        branches={[branch]}
        onDelete={(scope) => handleDelete(scope === DELETE_BRANCH_SCOPE.LOCAL_AND_REMOTE)}
        isOpen={displayModal}
        onOpenChange={setDisplayModal}
        isLoading={isDeleting}
      />
    </>
  );
};
