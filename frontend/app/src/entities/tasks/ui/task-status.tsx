import { LinkButton, type LinkButtonProps, Spinner, Tooltip } from "@infrahub/ui";
import { useQuery } from "@tanstack/react-query";

import TasksStatusIcon from "@/assets/icons/tasks-status.svg?react";

import { Icon } from "@/shared/components/display/icon";
import { Pulse } from "@/shared/components/ui/pulse";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { isTaskRunningOnBranchQueryOptions } from "@/entities/tasks/ui/queries/is-task-running-on-branch.query";
import { useTaskUrls } from "@/entities/tasks/ui/routing/task-urls";

export function TaskStatus() {
  const taskUrls = useTaskUrls();

  const { currentBranch } = useCurrentBranch();

  const {
    error,
    isPending,
    data: isTaskRunningOnBranch,
  } = useQuery({
    ...isTaskRunningOnBranchQueryOptions(currentBranch.name),
    refetchInterval: 10_000,
  });

  const commonButtonProps: LinkButtonProps = {
    shape: "square",
    variant: "outline",
    size: "sm",
    href: taskUrls.forBranch(currentBranch.name),
  };

  if (error) {
    const tooltipContent = "Error checking task status";
    return (
      <Tooltip message={tooltipContent}>
        <LinkButton {...commonButtonProps} aria-label={tooltipContent}>
          <Icon icon="mdi:error-outline" className="text-danger" />
        </LinkButton>
      </Tooltip>
    );
  }

  const tooltipContent = isTaskRunningOnBranch
    ? "Tasks running on this branch"
    : "View branch tasks";

  return (
    <Tooltip message={tooltipContent}>
      <LinkButton {...commonButtonProps} aria-label={tooltipContent}>
        {isPending ? <Spinner /> : <TasksStatusIcon />}
        {isTaskRunningOnBranch && (
          // biome-ignore lint/nursery/noTailwindArbitraryValue: pixel-nudge: centres the pulse dot on the button corner; 6.5px is off the 0.25rem grid and has no design meaning
          <Pulse className="right-[6.5px] bottom-[6.5px]" data-testid="pulse" />
        )}
      </LinkButton>
    </Tooltip>
  );
}
