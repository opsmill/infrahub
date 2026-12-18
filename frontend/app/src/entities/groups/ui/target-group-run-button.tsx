import { Button, type ButtonProps, Menu, MenuItem } from "@infrahub/ui";
import React from "react";
import { Text } from "react-aria-components";

import { Popover, PopoverContent, PopoverTrigger } from "@/shared/components/ui/popover";

import { DisabledRunButton } from "@/entities/definition-runs/ui/disabled-run-button";
import { RunButtonLabel } from "@/entities/definition-runs/ui/run-button-label";
import { TargetGroupMemberSelectionForm } from "@/entities/groups/ui/target-group-member-selection-form";

export interface TargetGroupRunButtonCopy {
  optionsLabel: string;
  allTargetsDescription: string;
  selectedTargetsDescription: string;
  submitLabel: string;
}

export interface TargetGroupRunButtonProps {
  groupId: string;
  copy: TargetGroupRunButtonCopy;
  isPending: boolean;
  isDisabled?: boolean;
  disabledReason?: string;
  onRun: (targetNodeIds?: string[]) => void;
  size?: ButtonProps["size"];
  variant?: ButtonProps["variant"];
}

export function TargetGroupRunButton({
  groupId,
  copy,
  isPending,
  isDisabled = false,
  disabledReason,
  onRun,
  size,
  variant = "active",
}: TargetGroupRunButtonProps) {
  const [isPopoverOpen, setIsPopoverOpen] = React.useState(false);
  const [showTargetForm, setShowTargetForm] = React.useState(false);

  const handlePopoverOpenChange = (open: boolean) => {
    setIsPopoverOpen(open);
    setShowTargetForm(false);
  };

  const handleRun = (targetNodeIds?: string[]) => {
    onRun(targetNodeIds);
    setIsPopoverOpen(false);
  };

  if (isDisabled && disabledReason) {
    return <DisabledRunButton reason={disabledReason} size={size} variant={variant} />;
  }

  return (
    <Popover open={isPopoverOpen} onOpenChange={handlePopoverOpenChange}>
      <PopoverTrigger asChild>
        <Button
          variant={variant}
          size={size}
          isPending={isPending}
          isDisabled={isPending || isDisabled}
        >
          <RunButtonLabel isPending={isPending} />
        </Button>
      </PopoverTrigger>

      <PopoverContent className="min-w-50 max-w-sm p-1" align="end">
        {showTargetForm ? (
          <TargetGroupMemberSelectionForm
            groupId={groupId}
            submitLabel={copy.submitLabel}
            onSubmit={handleRun}
            onCancel={() => setShowTargetForm(false)}
          />
        ) : (
          <Menu aria-label={copy.optionsLabel}>
            <MenuItem
              textValue="All targets"
              onAction={() => handleRun()}
              className="flex-col items-start gap-0"
            >
              <Text slot="label" className="font-semibold">
                All targets
              </Text>
              <Text slot="description" className="text-foreground-muted text-xs">
                {copy.allTargetsDescription}
              </Text>
            </MenuItem>
            <MenuItem
              textValue="Selected targets"
              onAction={() => setShowTargetForm(true)}
              className="flex-col items-start gap-0"
            >
              <Text slot="label" className="font-semibold">
                Selected targets
              </Text>
              <Text slot="description" className="text-foreground-muted text-xs">
                {copy.selectedTargetsDescription}
              </Text>
            </MenuItem>
          </Menu>
        )}
      </PopoverContent>
    </Popover>
  );
}
