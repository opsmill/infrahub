import { MenuItem } from "@infrahub/ui";
import { type MutationKey, useIsMutating } from "@tanstack/react-query";
import { PlayIcon } from "lucide-react";
import type React from "react";

import { showRunNotStartedAlert } from "@/entities/definition-runs/ui/run-not-started-alert";
import { useShowRunForNodeStartedAlert } from "@/entities/definition-runs/ui/run-started-alert";
import type { NodeTargetingDefinition } from "@/entities/groups/domain/model/node-targeting-definition";

export interface RunForNodeMenuItemProps {
  definition: NodeTargetingDefinition;
  nodeLabel: string;
  mutationKey: MutationKey;
  onRun: () => void;
}

export function RunForNodeMenuItem({
  definition,
  nodeLabel,
  mutationKey,
  onRun,
}: RunForNodeMenuItemProps) {
  // Read from the mutation cache, so the item stays disabled when the menu reopens during the run.
  const isPending = useIsMutating({ mutationKey }) > 0;
  const tooltip = definition.isMember
    ? `Runs ${definition.label} for ${nodeLabel} only, not for every member of ${definition.groupLabel}`
    : `${nodeLabel} is not a member of the target group ${definition.groupLabel}`;

  return (
    <MenuItem
      id={definition.id}
      textValue={`Run ${definition.label}`}
      isDisabled={!definition.isMember || isPending}
      tooltip={tooltip}
      showTooltipWhenEnabled={definition.isMember}
      onAction={onRun}
    >
      <PlayIcon />
      <span>Run {definition.label}</span>
    </MenuItem>
  );
}

export interface UseRunForNodeMutationCallbacksParams {
  startedMessage: React.ReactNode;
  runLabel: string;
}

// Choosing the item closes the menu and unmounts it before the request returns, so these callbacks
// go to the mutation hook: callbacks given to mutate would not run.
export function useRunForNodeMutationCallbacks({
  startedMessage,
  runLabel,
}: UseRunForNodeMutationCallbacksParams) {
  const showRunForNodeStartedAlert = useShowRunForNodeStartedAlert();
  return {
    onSuccess: ({ taskId }: { taskId: string }) => {
      showRunForNodeStartedAlert(startedMessage, taskId);
    },
    onError: (error: Error) => {
      showRunNotStartedAlert(runLabel, error.message);
    },
  };
}
