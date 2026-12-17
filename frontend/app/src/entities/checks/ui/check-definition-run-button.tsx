import { Button, type ButtonProps, Tooltip } from "@infrahub/ui";
import { PlayIcon } from "lucide-react";
import { Link, useParams } from "react-router";
import { toast } from "react-toastify";

import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";

import { useCanRunCheckDefinitions } from "@/entities/checks/ui/hooks/use-can-run-check-definitions";
import { useRunCheckDefinitionMutation } from "@/entities/checks/ui/queries/run-check-definition.mutation";
import {
  TargetGroupRunButton,
  type TargetGroupRunButtonCopy,
} from "@/entities/groups/ui/target-group-run-button";
import { getObjectDetailsUrl } from "@/entities/nodes/object/ui/routing/object-urls";
import { getTaskDetailsUrl } from "@/entities/tasks/ui/routing/task-urls";

const CHECK_RUN_COPY: TargetGroupRunButtonCopy = {
  optionsLabel: "Run check options",
  allTargetsDescription: "Run for all members of the target group",
  selectedTargetsDescription: "Choose specific members of the target group",
  submitLabel: "Run check",
};

export interface CheckDefinitionRunButtonProps {
  checkDefinitionId: string;
  checkDefinitionLabel: string;
  groupId?: string;
  size?: ButtonProps["size"];
  variant?: ButtonProps["variant"];
}

export function CheckDefinitionRunButton({
  checkDefinitionId,
  checkDefinitionLabel,
  groupId,
  size,
  variant = "active",
}: CheckDefinitionRunButtonProps) {
  const permission = useCanRunCheckDefinitions();
  const { objectKind, objectId } = useParams<{ objectKind: string; objectId: string }>();
  const { isPending, mutate } = useRunCheckDefinitionMutation({
    onSuccess: ({ taskId }) => {
      const url =
        objectKind && objectId
          ? getObjectDetailsUrl(objectKind, objectId, undefined, `tasks/${taskId}`)
          : getTaskDetailsUrl(taskId);

      toast(<CheckStartedAlert checkDefinitionLabel={checkDefinitionLabel} taskUrl={url} />);
    },
    onError: (error) => {
      toast(
        <Alert
          type={ALERT_TYPES.ERROR}
          message={`Could not start check ${checkDefinitionLabel}: ${error.message}`}
        />
      );
    },
  });

  const handleRun = (targetNodeIds?: string[]) => {
    mutate({ checkDefinitionId, targetNodeIds });
  };

  if (groupId) {
    return (
      <TargetGroupRunButton
        groupId={groupId}
        copy={CHECK_RUN_COPY}
        isPending={isPending}
        isDisabled={!permission.isAllowed}
        disabledReason={permission.isAllowed ? undefined : permission.message}
        onRun={handleRun}
        size={size}
        variant={variant}
      />
    );
  }

  if (!permission.isAllowed) {
    return (
      <Tooltip message={permission.message}>
        <Button variant={variant} size={size} isDisabledAndFocusable>
          <PlayIcon className="size-4" />
          Run
        </Button>
      </Tooltip>
    );
  }

  return (
    <Button
      variant={variant}
      size={size}
      isPending={isPending}
      isDisabled={isPending}
      onPress={() => handleRun()}
    >
      {!isPending && <PlayIcon className="size-4" />}
      Run
    </Button>
  );
}

interface CheckStartedAlertProps {
  checkDefinitionLabel: string;
  taskUrl: string;
}

function CheckStartedAlert({ checkDefinitionLabel, taskUrl }: CheckStartedAlertProps) {
  return (
    <Alert
      type={ALERT_TYPES.SUCCESS}
      message={
        <>
          Check {checkDefinitionLabel} started.
          <br />
          <Link to={taskUrl} className="flex items-center gap-1 underline">
            View task details
          </Link>
        </>
      }
    />
  );
}
