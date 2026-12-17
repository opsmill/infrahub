import { Button, type ButtonProps } from "@infrahub/ui";
import { PlayIcon } from "lucide-react";
import { toast } from "react-toastify";

import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";

import { useCanRunCheckDefinitions } from "@/entities/checks/ui/hooks/use-can-run-check-definitions";
import { useRunCheckDefinitionMutation } from "@/entities/checks/ui/queries/run-check-definition.mutation";
import { useShowDefinitionRunStartedAlert } from "@/entities/groups/ui/definition-run-started-alert";
import { DisabledRunButton } from "@/entities/groups/ui/disabled-run-button";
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
  const showRunStartedAlert = useShowDefinitionRunStartedAlert();
  const { isPending, mutate } = useRunCheckDefinitionMutation({
    onSuccess: ({ taskId }) => {
      showRunStartedAlert(`Check ${checkDefinitionLabel} started.`, taskId);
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
    return <DisabledRunButton reason={permission.message} size={size} variant={variant} />;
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
