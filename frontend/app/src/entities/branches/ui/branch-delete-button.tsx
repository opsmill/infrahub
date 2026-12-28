import { Button } from "@infrahub/ui";

import { Icon } from "@/shared/components/display/icon";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import type { BranchDetail } from "@/entities/branches/domain/model/branch";
import {
  ModalDeleteBranch,
  useDeleteBranchDialog,
} from "@/entities/branches/ui/modal-delete-branch";

type BranchDeleteButtonProps = {
  branch: BranchDetail;
};

export const BranchDeleteButton = ({ branch }: BranchDeleteButtonProps) => {
  const { isAuthenticated } = useAuth();
  const deletion = useDeleteBranchDialog(branch);

  const isDisabled = !isAuthenticated || !!branch.is_default || deletion.isPending;

  return (
    <>
      <Button isDisabled={isDisabled} onPress={deletion.open} variant="danger">
        Delete
        <Icon icon="mdi:delete-outline" className="text-base" aria-hidden="true" />
      </Button>

      <ModalDeleteBranch {...deletion.dialogProps} />
    </>
  );
};
