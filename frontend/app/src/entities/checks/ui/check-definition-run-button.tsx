import { Button, type ButtonProps } from "@infrahub/ui";
import { toast } from "react-toastify";

import { CheckNotStartedAlert } from "@/entities/checks/ui/check-not-started-alert";
import { useCanRunCheckDefinitions } from "@/entities/checks/ui/hooks/use-can-run-check-definitions";
import { useRunCheckDefinitionMutation } from "@/entities/checks/ui/queries/run-check-definition.mutation";
import { DisabledRunButton } from "@/entities/groups/ui/disabled-run-button";
import { RunButtonLabel } from "@/entities/groups/ui/run-button-label";
import { useShowDefinitionRunStartedAlert } from "@/entities/groups/ui/run-started-alert";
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
  const permission = useCanRunCheckDefinitions();
  const showRunStartedAlert = useShowDefinitionRunStartedAlert();
  const { isPending, mutate } = useRunCheckDefinitionMutation({
    onSuccess: ({ taskId }) => {
      showRunStartedAlert(`Check ${checkDefinitionLabel} started.`, taskId);
    },
    onError: (error) => {
      toast(<CheckNotStartedAlert checkLabel={checkDefinitionLabel} reason={error.message} />);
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
