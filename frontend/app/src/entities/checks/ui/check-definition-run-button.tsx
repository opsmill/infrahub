import { Button, type ButtonProps } from "@infrahub/ui";
import { useParams } from "react-router";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import {
  CheckRunStartedMessage,
  useCheckInstancesUrl,
} from "@/entities/checks/ui/check-run-started-message";
import { useCanRunCheckDefinitions } from "@/entities/checks/ui/hooks/use-can-run-check-definitions";
import { useRunCheckDefinitionMutation } from "@/entities/checks/ui/queries/run-check-definition.mutation";
import { DisabledRunButton } from "@/entities/definition-runs/ui/disabled-run-button";
import { RunButtonLabel } from "@/entities/definition-runs/ui/run-button-label";
import { showRunNotStartedAlert } from "@/entities/definition-runs/ui/run-not-started-alert";
import { useShowDefinitionRunStartedAlert } from "@/entities/definition-runs/ui/run-started-alert";
import {
  TargetGroupRunButton,
  type TargetGroupRunButtonCopy,
} from "@/entities/groups/ui/target-group-run-button";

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
}

export function CheckDefinitionRunButton({
  checkDefinitionId,
  checkDefinitionLabel,
  groupId,
  size,
}: CheckDefinitionRunButtonProps) {
  const checkInstancesUrl = useCheckInstancesUrl();

  const { objectKind } = useParams();
  const { currentBranch } = useCurrentBranch();
  const permission = useCanRunCheckDefinitions();
  const showRunStartedAlert = useShowDefinitionRunStartedAlert();
  const { isPending, mutate } = useRunCheckDefinitionMutation({
    onSuccess: ({ taskId }) => {
      showRunStartedAlert(
        <CheckRunStartedMessage
          url={checkInstancesUrl(checkDefinitionId, currentBranch.name, objectKind)}
        >
          {`Check ${checkDefinitionLabel} started.`}
        </CheckRunStartedMessage>,
        taskId
      );
    },
    onError: (error) => {
      showRunNotStartedAlert(`check ${checkDefinitionLabel}`, error.message);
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
      />
    );
  }

  if (!permission.isAllowed) {
    return <DisabledRunButton reason={permission.message} size={size} variant="active" />;
  }

  return (
    <Button
      variant="active"
      size={size}
      isPending={isPending}
      isDisabled={isPending}
      onPress={() => handleRun()}
    >
      <RunButtonLabel isPending={isPending} />
    </Button>
  );
}
