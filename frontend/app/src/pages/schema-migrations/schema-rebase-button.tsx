import { useQueryClient } from "@tanstack/react-query";

import { useGetBranchActionState } from "@/entities/branches/ui/queries/get-branch-action-state.query";
import { DiffRebaseButton } from "@/entities/diff/ui/diff-rebase-button";
import { REBASE_BRANCH } from "@/entities/permission/domain/model/permission";
import { useHasGlobalPermission } from "@/entities/permission/ui/queries/has-global-permission.query";
import { schemaChangesQueryKeys } from "@/entities/schema-changes/ui/queries/schema-change.query-keys";
import { BRANCH_REBASE_WORKFLOW, TASK_ONGOING_STATES } from "@/entities/tasks/domain/model/task";

export function SchemaRebaseButton({ branchName }: { branchName: string }) {
  const client = useQueryClient();
  const permission = useHasGlobalPermission(REBASE_BRANCH);
  const rebases = useGetBranchActionState({
    branchName,
    workflow: [BRANCH_REBASE_WORKFLOW],
    state: TASK_ONGOING_STATES,
  });
  return (
    <DiffRebaseButton
      branchName={branchName}
      isDisabled={!permission.data || !rebases.isSuccess || rebases.data.ongoingTaskCount > 0}
      onRebased={() =>
        client.invalidateQueries({ queryKey: schemaChangesQueryKeys.branch(branchName) })
      }
    />
  );
}
