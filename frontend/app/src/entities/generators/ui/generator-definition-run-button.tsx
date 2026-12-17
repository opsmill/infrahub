import type { ButtonProps } from "@infrahub/ui";
import { Link, useParams } from "react-router";
import { toast } from "react-toastify";

import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { useRunGeneratorMutation } from "@/entities/generators/ui/queries/run-generator.mutation";
import {
  TargetGroupRunButton,
  type TargetGroupRunButtonCopy,
} from "@/entities/groups/ui/target-group-run-button";
import { getObjectDetailsUrl } from "@/entities/nodes/object/ui/routing/object-urls";
import { getTaskDetailsUrl } from "@/entities/tasks/ui/routing/task-urls";

const GENERATOR_RUN_COPY: TargetGroupRunButtonCopy = {
  optionsLabel: "Run generator options",
  allTargetsDescription: "Generate for all members in the target group",
  selectedTargetsDescription: "Choose specific members of target group",
  submitLabel: "Run Generator",
};

export interface RunGeneratorActionProps {
  generatorId: string;
  groupId: string;
  size?: ButtonProps["size"];
  variant?: ButtonProps["variant"];
}

export function GeneratorDefinitionRunButton({
  generatorId,
  groupId,
  size,
  variant,
}: RunGeneratorActionProps) {
  const { isPending, mutate } = useRunGeneratorMutation();
  const { isAuthenticated } = useAuth();
  const { objectKind, objectId } = useParams<{ objectKind: string; objectId: string }>();

  const handleRunGenerator = (targetNodeIds?: string[]) => {
    mutate(
      { generatorId, targetNodeIds },
      {
        onSuccess: ({ taskId }) => {
          const url =
            objectKind && objectId
              ? getObjectDetailsUrl(objectKind, objectId, undefined, `tasks/${taskId}`)
              : getTaskDetailsUrl(taskId);

          toast(
            <Alert
              type={ALERT_TYPES.SUCCESS}
              message={
                <>
                  Generator started successfully.
                  <br />
                  <Link to={url} className="flex items-center gap-1 underline">
                    View task details
                  </Link>
                </>
              }
            />
          );
        },
      }
    );
  };

  return (
    <TargetGroupRunButton
      groupId={groupId}
      copy={GENERATOR_RUN_COPY}
      isPending={isPending}
      isDisabled={!isAuthenticated}
      onRun={handleRunGenerator}
      size={size}
      variant={variant}
    />
  );
}
