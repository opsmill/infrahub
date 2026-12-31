import { Button } from "@infrahub/ui";
import { useQueryClient } from "@tanstack/react-query";
import { ArrowUpRightIcon } from "lucide-react";
import { useState } from "react";
import { useResolvedPath } from "react-router";
import { toast } from "react-toastify";

import { Row } from "@/shared/components/container";
import { Icon } from "@/shared/components/display/icon";
import { ModalConfirm } from "@/shared/components/modals/modal-confirm";
import { ModalDanger } from "@/shared/components/modals/modal-danger";
import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";
import { Link } from "@/shared/components/ui/link";

import { useCancelTaskMutation } from "@/entities/tasks/ui/queries/cancel-task.mutation";
import { useRetryTaskMutation } from "@/entities/tasks/ui/queries/retry-task.mutation";
import { tasksQueryKeys } from "@/entities/tasks/ui/queries/tasks.query-keys";
import { useTaskUrls } from "@/entities/tasks/ui/routing/task-urls";

type TaskAction = {
  action: string;
  available: boolean;
  unavailability_reason?: string | null;
};

export type TaskActionsTask = {
  id: string;
  title: string;
  state?: string | null;
  available_actions: TaskAction[];
};

const formatState = (state?: string | null) => {
  if (!state) return "settled";
  return state.charAt(0).toUpperCase() + state.slice(1).toLowerCase();
};

const isActionAvailable = (task: TaskActionsTask, action: string) =>
  task.available_actions.some((entry) => entry.action === action && entry.available);

export const TaskActions = ({ task, className }: { task: TaskActionsTask; className?: string }) => {
  const taskUrls = useTaskUrls();
  const listPath = useResolvedPath("..", { relative: "path" }).pathname;

  const queryClient = useQueryClient();
  const [isRetryConfirmOpen, setIsRetryConfirmOpen] = useState(false);
  const [isCancelConfirmOpen, setIsCancelConfirmOpen] = useState(false);

  const retryMutation = useRetryTaskMutation({
    onSuccess: async (result) => {
      setIsRetryConfirmOpen(false);
      const message = result ? (
        <>
          Task retried.{" "}
          <Link
            to={taskUrls.details(result, listPath)}
            className="inline-flex items-center gap-1 underline"
          >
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

  const canRetry = isActionAvailable(task, "RETRY");
  const canCancel = isActionAvailable(task, "CANCEL");

  return (
    <Row className={className}>
      {canRetry && (
        <Button variant="outline" onPress={() => setIsRetryConfirmOpen(true)}>
          <Icon icon="mdi:restore" />
          Retry
        </Button>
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
        description={`This creates a new task with the same settings. The current one stays ${formatState(task.state)}. Track progress in the new run.`}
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
