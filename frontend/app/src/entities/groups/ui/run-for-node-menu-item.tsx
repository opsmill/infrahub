import { MenuItem } from "@infrahub/ui";
import { PlayIcon } from "lucide-react";

export interface RunForNodeMenuItemProps {
  id: string;
  definitionLabel: string;
  nodeLabel: string;
  groupLabel: string;
  isMember: boolean;
  isPending: boolean;
  onRun: () => void;
}

export function RunForNodeMenuItem({
  id,
  definitionLabel,
  nodeLabel,
  groupLabel,
  isMember,
  isPending,
  onRun,
}: RunForNodeMenuItemProps) {
  const tooltip = isMember
    ? `Runs ${definitionLabel} for ${nodeLabel} only, not for every member of ${groupLabel}`
    : `${nodeLabel} is not a member of the target group ${groupLabel}`;

  return (
    <MenuItem
      id={id}
      textValue={`Run ${definitionLabel}`}
      isDisabled={!isMember || isPending}
      tooltip={tooltip}
      showTooltipWhenEnabled={isMember}
      onAction={onRun}
    >
      <PlayIcon />
      <span>Run {definitionLabel}</span>
    </MenuItem>
  );
}
