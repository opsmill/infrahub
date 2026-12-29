import { Tooltip } from "@infrahub/ui";

import { Icon } from "@/shared/components/display/icon";

export function BranchGitSyncBadge() {
  return (
    <Tooltip message="Synced with Git" nonInteractiveTrigger>
      <span className="bg-custom-blue-700/10 text-custom-blue-700 inline-flex shrink-0 items-center justify-center rounded-full p-1.5">
        <Icon icon={"mdi:source-branch"} className="size-4" />
      </span>
    </Tooltip>
  );
}
