import { Button, Menu, MenuItem, MenuTrigger, Popover } from "@infrahub/ui";
import { Trash2Icon } from "lucide-react";
import { useState } from "react";
import { toast } from "react-toastify";

import { Icon } from "@/shared/components/display/icon";
import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import type { BranchListItem } from "@/entities/branches/domain/model/branch";
import { useNavigateAfterBranchRemoval } from "@/entities/branches/ui/hooks/use-navigate-after-branch-removal";
import { DELETE_BRANCH_SCOPE, ModalDeleteBranch } from "@/entities/branches/ui/modal-delete-branch";
import { useDeleteBranchMutation } from "@/entities/branches/ui/queries/delete-branch.mutation";
import { getBranchDetailsUrl } from "@/entities/branches/ui/routing/branch-urls";
import { StickyRightCell } from "@/entities/nodes/object/ui/object-table/cells/style";

export interface BranchActionsCellProps {
  branch: BranchListItem;
}

export function BranchActionsCell({ branch }: BranchActionsCellProps) {
  const { isAuthenticated } = useAuth();
  const [showDeleteModal, setShowDeleteModal] = useState(false);
  const { clearBranchIfCurrent } = useNavigateAfterBranchRemoval();
  const { mutateAsync: deleteBranch, isPending: isDeleting } = useDeleteBranchMutation({
    leaveDeletedBranch: clearBranchIfCurrent,
  });

  const isDeleteAllowed = isAuthenticated && !branch.is_default;

  const handleDelete = async (deleteFromGit: boolean) => {
    await deleteBranch({ name: branch.name, deleteFromGit }).catch((error: Error) => {
      toast(<Alert type={ALERT_TYPES.ERROR} message={error.message} />);
    });
    setShowDeleteModal(false);
  };

  return (
    <>
      <StickyRightCell className="h-auto min-h-14">
        <MenuTrigger>
          <Button
            size="sm"
            shape="square"
            variant="ghost"
            data-testid={`branch-actions-cell-${branch.name}`}
          >
            <Icon icon={"mdi:dots-vertical"} className="text-subtle-muted" />
          </Button>

          <Popover placement="bottom end">
            <Menu aria-label="Branch actions">
              <MenuItem href={getBranchDetailsUrl(branch.name)}>
                <Icon icon="mdi:arrow-expand" />
                <span>View details</span>
              </MenuItem>

              <MenuItem
                isDisabled={!isDeleteAllowed}
                tooltip={branch.is_default ? "Cannot delete the default branch" : "Login required"}
                className="text-danger"
                onAction={() => setShowDeleteModal(true)}
              >
                <Trash2Icon />
                <span>Delete</span>
              </MenuItem>
            </Menu>
          </Popover>
        </MenuTrigger>
      </StickyRightCell>

      <ModalDeleteBranch
        branches={[branch]}
        onDelete={(scope) => handleDelete(scope === DELETE_BRANCH_SCOPE.LOCAL_AND_REMOTE)}
        isOpen={showDeleteModal}
        onOpenChange={setShowDeleteModal}
        isLoading={isDeleting}
      />
    </>
  );
}
