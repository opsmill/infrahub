import { Button, Tooltip } from "@infrahub/ui";
import { useQueryClient } from "@tanstack/react-query";
import { ArrowUpRightIcon } from "lucide-react";
import { useState } from "react";
import { useLocation } from "react-router";
import { toast } from "react-toastify";

import { constructPath } from "@/shared/api/rest/fetch";
import { Row } from "@/shared/components/container";
import { Icon } from "@/shared/components/display/icon";
import { ModalConfirm } from "@/shared/components/modals/modal-confirm";
import { ModalDanger } from "@/shared/components/modals/modal-danger";
import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";
import { Link } from "@/shared/components/ui/link";

import {
  ARTIFACT_DEFINITION_CHECK_WORKFLOW,
  ARTIFACT_TARGET_CHECK_WORKFLOW,
} from "@/entities/tasks/domain/model/task";
import { isArtifactCheckWorkflow } from "@/entities/tasks/domain/rules/is-artifact-check-workflow";
import { useCancelTaskMutation } from "@/entities/tasks/ui/queries/cancel-task.mutation";
import { useRetryTaskMutation } from "@/entities/tasks/ui/queries/retry-task.mutation";
import { tasksQueryKeys } from "@/entities/tasks/ui/queries/tasks.query-keys";

type TaskAction = {
  action: string;
  available: boolean;
  unavailability_reason?: string | null;
};

export type TaskActionsTask = {
  id: string;
  title: string;
  state?: string | null;
  workflow?: string | null;
  available_actions: TaskAction[];
};

const formatState = (state?: string | null) => {
  if (!state) return "settled";
  return state.charAt(0).toUpperCase() + state.slice(1).toLowerCase();
};

const ARTIFACT_CHECKS_OF_RETRY: Record<string, string> = {
  [ARTIFACT_TARGET_CHECK_WORKFLOW]: "the failed or unfinished artifact check of this task's target",
  [ARTIFACT_DEFINITION_CHECK_WORKFLOW]:
    "every failed or unfinished artifact check of this task's artifact definition",
};

const getRetryDescription = (task: TaskActionsTask) => {
  const currentState = formatState(task.state);
  const artifactChecks = task.workflow ? ARTIFACT_CHECKS_OF_RETRY[task.workflow] : undefined;
  if (artifactChecks) {
    return `This runs ${artifactChecks} again. The current task stays ${currentState}. View the result in the CI Pipeline tab of the proposed change.`;
  }
  return `This creates a new task with the same settings. The current one stays ${currentState}. Track progress in the new run.`;
};

const findAction = (task: TaskActionsTask, action: string) =>
  task.available_actions.find((entry) => entry.action === action);

export const TaskActions = ({ task, className }: { task: TaskActionsTask; className?: string }) => {
  const queryClient = useQueryClient();
  const { pathname } = useLocation();
  const [isRetryConfirmOpen, setIsRetryConfirmOpen] = useState(false);
  const [isCancelConfirmOpen, setIsCancelConfirmOpen] = useState(false);

  const retryMutation = useRetryTaskMutation({
    onSuccess: async (result) => {
      setIsRetryConfirmOpen(false);
      // The new run is a sibling of the current one, so swap the task id in the path we are
      // already on. This keeps the link pointing at whichever task view the retry was triggered
      // from — the standalone task page or an object's task tab.
      const newRunPath = constructPath(`${pathname.replace(/\/[^/]+\/?$/, "")}/${result}`);
      const message = result ? (
        <>
          Task retried.{" "}
          <Link to={newRunPath} className="inline-flex items-center gap-1 underline">
            View new run <ArrowUpRightIcon className="size-3.5" />
          </Link>
        </>
      ) : (
        "Task retried."
      );
      toast(<Alert type={ALERT_TYPES.SUCCESS} message={message} />);
      await queryClient.invalidateQueries({ queryKey: tasksQueryKeys.all });
    },
    onError: (error) => {
      toast(<Alert type={ALERT_TYPES.ERROR} message={`Error: ${error.message}`} />);
    },
  });

  const cancelMutation = useCancelTaskMutation({
    onSuccess: async () => {
      setIsCancelConfirmOpen(false);
      toast(<Alert type={ALERT_TYPES.SUCCESS} message="Task cancelled." />);
      await queryClient.invalidateQueries({ queryKey: tasksQueryKeys.all });
    },
    onError: (error) => {
      toast(<Alert type={ALERT_TYPES.ERROR} message={`Error: ${error.message}`} />);
    },
  });

  const retryAction = findAction(task, "RETRY");
  const canRetry = retryAction?.available ?? false;
  // The run of an artifact check task does not show whether a check failed, so its details page
  // has to say why the retry is refused.
  const isRetryRefused = isArtifactCheckWorkflow(task.workflow) && retryAction?.available === false;
  const canCancel = findAction(task, "CANCEL")?.available ?? false;

  return (
    <Row className={className}>
      {(canRetry || isRetryRefused) && (
        <Tooltip
          message={isRetryRefused ? retryAction?.unavailability_reason : undefined}
          className="max-w-xs"
        >
          <Button
            variant="outline"
            isDisabledAndFocusable={isRetryRefused}
            onPress={() => setIsRetryConfirmOpen(true)}
          >
            <Icon icon="mdi:restore" />
            Retry
          </Button>
        </Tooltip>
      )}

      {canCancel && (
        <Button variant="outline" onPress={() => setIsCancelConfirmOpen(true)}>
          <Icon icon="mdi:close" />
          Cancel
        </Button>
      )}

      <ModalConfirm
        isOpen={isRetryConfirmOpen}
        onOpenChange={setIsRetryConfirmOpen}
        title={`Retry "${task.title}" task?`}
        description={getRetryDescription(task)}
        confirmLabel="Retry"
        isLoading={retryMutation.isPending}
        onConfirm={() => retryMutation.mutate({ id: task.id })}
      />

      <ModalDanger
        isOpen={isCancelConfirmOpen}
        onOpenChange={setIsCancelConfirmOpen}
        title={`Cancel "${task.title}" task?`}
        description="This stops the task and skips its remaining retries. It will be marked cancelled and won't run again."
        confirmLabel="Cancel task"
        cancelLabel="Keep task"
        isLoading={cancelMutation.isPending}
        onConfirm={() => cancelMutation.mutate({ id: task.id })}
      />
    </Row>
  );
};
