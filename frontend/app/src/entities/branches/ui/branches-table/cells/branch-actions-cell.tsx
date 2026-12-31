import { Button, Menu, MenuItem, MenuTrigger, Popover } from "@infrahub/ui";
import { Trash2Icon } from "lucide-react";

import { Icon } from "@/shared/components/display/icon";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import type { BranchListItem } from "@/entities/branches/domain/model/branch";
import {
  ModalDeleteBranch,
  useDeleteBranchDialog,
} from "@/entities/branches/ui/modal-delete-branch";
import { useBranchUrls } from "@/entities/branches/ui/routing/branch-urls";
import { StickyRightCell } from "@/entities/nodes/object/ui/object-table/cells/style";

export interface BranchActionsCellProps {
  branch: BranchListItem;
}

export function BranchActionsCell({ branch }: BranchActionsCellProps) {
  const branchUrls = useBranchUrls();

  const { isAuthenticated } = useAuth();
  const deletion = useDeleteBranchDialog(branch);

  let deleteDisabledReason: string | undefined;
  if (branch.is_default) deleteDisabledReason = "Cannot delete the default branch";
  else if (!isAuthenticated) deleteDisabledReason = "Login required";
  else if (deletion.isPending) deleteDisabledReason = "Deletion in progress";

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
              <MenuItem href={branchUrls.details(branch.name)}>
                <Icon icon="mdi:arrow-expand" />
                <span>View details</span>
              </MenuItem>

              <MenuItem
                isDisabled={!!deleteDisabledReason}
                tooltip={deleteDisabledReason}
                className="text-danger"
                onAction={deletion.open}
              >
                <Trash2Icon />
                <span>Delete</span>
              </MenuItem>
            </Menu>
          </Popover>
        </MenuTrigger>
      </StickyRightCell>

      <ModalDeleteBranch {...deletion.dialogProps} />
    </>
  );
}
