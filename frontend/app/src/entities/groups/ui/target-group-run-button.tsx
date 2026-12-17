import { Button, type ButtonProps, Menu, MenuItem, Tooltip } from "@infrahub/ui";
import { PlayIcon } from "lucide-react";
import { useState } from "react";
import { Text } from "react-aria-components";

import { Popover, PopoverContent, PopoverTrigger } from "@/shared/components/ui/popover";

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
  const [isPopoverOpen, setIsPopoverOpen] = useState(false);
  const [showTargetForm, setShowTargetForm] = useState(false);

  const handlePopoverOpenChange = (open: boolean) => {
    setIsPopoverOpen(open);
    setShowTargetForm(false);
  };

  const handleRun = (targetNodeIds?: string[]) => {
    onRun(targetNodeIds);
    setIsPopoverOpen(false);
  };

  if (isDisabled && disabledReason) {
    return (
      <Tooltip message={disabledReason}>
        <Button variant={variant} size={size} isDisabledAndFocusable>
          <PlayIcon className="size-4" />
          Run
        </Button>
      </Tooltip>
    );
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
          {!isPending && <PlayIcon className="size-4" />}
          Run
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
            <MenuItem onAction={() => handleRun()} className="flex-col items-start gap-0">
              <Text slot="label" className="font-semibold">
                All targets
              </Text>
              <Text slot="description" className="text-foreground-muted text-xs">
                {copy.allTargetsDescription}
              </Text>
            </MenuItem>
            <MenuItem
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
