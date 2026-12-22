import { Button, type ButtonProps } from "@infrahub/ui";
import { useQueryClient } from "@tanstack/react-query";
import { toast } from "react-toastify";

import { Icon } from "@/shared/components/display/icon";
import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";

import { useRebaseBranch } from "@/entities/branches/ui/queries/rebase-branch.mutation";
import { useUpdateDiffMutation } from "@/entities/diff/ui/queries/update-diff.mutation";
import { invalidateSchemaQueries } from "@/entities/schema/ui/queries/invalidate-schema-queries";

export interface DiffRebaseButtonProps extends ButtonProps {
  branchName: string;
  onRebased?: () => Promise<void>;
}

export function DiffRebaseButton({ branchName, onRebased, ...props }: DiffRebaseButtonProps) {
  const queryClient = useQueryClient();
  const updateDiffMutation = useUpdateDiffMutation();
  const rebaseBranchMutation = useRebaseBranch();

  const handleRebase = async () => {
    try {
      await rebaseBranchMutation.mutateAsync({ branchName });
      toast(<Alert type={ALERT_TYPES.SUCCESS} message="Branch rebased!" />);
      invalidateSchemaQueries(queryClient);
      await Promise.all([onRebased?.(), updateDiffMutation.mutateAsync(branchName)]);
    } catch (error: unknown) {
      if (error instanceof Error) {
        toast(<Alert type={ALERT_TYPES.ERROR} message={error.message} />);
      }
    }
  };

  return (
    <Button
      size="sm"
      variant="outline"
      {...props}
      onPress={handleRebase}
      isPending={rebaseBranchMutation.isPending || updateDiffMutation.isPending}
      isDisabled={
        props.isDisabled || rebaseBranchMutation.isPending || updateDiffMutation.isPending
      }
    >
      <Icon icon="mdi:source-branch-sync" aria-hidden="true" />
      Rebase
    </Button>
  );
}
