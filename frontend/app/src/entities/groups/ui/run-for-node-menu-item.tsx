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
  const notMemberMessage = isMember
    ? undefined
    : `${nodeLabel} is not a member of the target group ${groupLabel}`;

  return (
    <MenuItem
      id={id}
      textValue={`Run ${definitionLabel}`}
      isDisabled={!isMember || isPending}
      tooltip={notMemberMessage}
      onAction={onRun}
    >
      <PlayIcon />
      <span>Run {definitionLabel}</span>
    </MenuItem>
  );
}
