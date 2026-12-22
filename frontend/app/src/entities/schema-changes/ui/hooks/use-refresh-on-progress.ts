import { useQueryClient } from "@tanstack/react-query";
import React from "react";

import { SchemaChangeStatus } from "@/shared/api/graphql/generated/types";

import { invalidateSchemaQueries } from "@/entities/schema/ui/queries/invalidate-schema-queries";
import type { SchemaChangeDetail } from "@/entities/schema-changes/domain/model/schema-change";
import {
  getStagedStateOf,
  isStagedStateRunning,
} from "@/entities/schema-changes/domain/rules/staged-schema-change";
import { schemaChangesQueryKeys } from "@/entities/schema-changes/ui/queries/schema-change.query-keys";

export function useRefreshOnProgress(change: SchemaChangeDetail | undefined) {
  const stagedState = getStagedStateOf(change);
  const queryClient = useQueryClient();
  const status = change?.status;
  const branchName = change?.branch;
  const previous = React.useRef({ status, stagedState });

  React.useEffect(() => {
    const { status: lastStatus, stagedState: lastStagedState } = previous.current;
    previous.current = { status, stagedState };
    if (!branchName) return;

    // An apply can succeed or fail between polls without a visible running step.
    const applied =
      status === SchemaChangeStatus.APPLIED &&
      (lastStatus === SchemaChangeStatus.STAGED || lastStatus === SchemaChangeStatus.RUNNING);
    const loadFinished = lastStatus === SchemaChangeStatus.RUNNING && status !== lastStatus;
    const stagedChanged = lastStagedState !== null && lastStagedState !== stagedState;
    const stagedFinished = stagedChanged && isStagedStateRunning(lastStagedState);
    if (applied) invalidateSchemaQueries(queryClient);
    if (applied || loadFinished || stagedFinished) {
      queryClient.invalidateQueries({ queryKey: schemaChangesQueryKeys.branch(branchName) });
    } else if (stagedChanged && stagedState) {
      queryClient.invalidateQueries({ queryKey: schemaChangesQueryKeys.staged({ branchName }) });
    }
  }, [status, branchName, stagedState, queryClient]);

  return stagedState;
}
