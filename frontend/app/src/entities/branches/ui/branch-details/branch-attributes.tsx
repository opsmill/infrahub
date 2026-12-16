import { Card, CardContent, CardHeader, Tooltip } from "@infrahub/ui";
import {
  BoxIcon,
  CheckIcon,
  CircleIcon,
  GitCommitIcon,
  IdCardIcon,
  InfoIcon,
  LayersIcon,
  RefreshCwIcon,
  XIcon,
} from "lucide-react";

import { BranchStatus } from "@/shared/api/graphql/generated/types";
import { DateDisplay } from "@/shared/components/display/date-display";
import { classNames } from "@/shared/utils/common";

import type { BranchDetail } from "@/entities/branches/domain/model/branch";
import { SYNC_WITH_GIT_DESCRIPTION } from "@/entities/branches/domain/model/branch";
import { BranchStatusBadge } from "@/entities/branches/ui/branch-list-item/branch-status-badge";
import { BranchSchemaSummary } from "@/entities/schema-changes/ui/branch-schema-summary";

interface BranchAttributesProps {
  branch: BranchDetail;
}

export function BranchAttributes({ branch }: BranchAttributesProps) {
  return (
    <Card>
      <CardHeader>Details</CardHeader>
      {/* biome-ignore lint/nursery/noTailwindArbitraryValue: structure: single-site intrinsic track list; the sizes are structural, not design values */}
      <CardContent className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-1.5">
        <BranchAttributeLabel>
          <IdCardIcon className="size-3.5" /> Name
        </BranchAttributeLabel>
        <BranchAttributeValue>{branch.name}</BranchAttributeValue>

        {branch.status !== BranchStatus.OPEN && (
          <>
            <BranchAttributeLabel>
              <CircleIcon className="size-3.5" /> Status
            </BranchAttributeLabel>
            <BranchAttributeValue>
              <BranchStatusBadge status={branch.status} showOpen />
            </BranchAttributeValue>
          </>
        )}

        <BranchAttributeLabel>
          <LayersIcon className="size-3.5" /> Schema
        </BranchAttributeLabel>
        <BranchAttributeValue>
          <BranchSchemaSummary branchName={branch.name} />
        </BranchAttributeValue>

        <BranchAttributeLabel>
          <RefreshCwIcon className="size-3.5" /> Sync with Git
          <Tooltip message={SYNC_WITH_GIT_DESCRIPTION} className="max-w-xs" nonInteractiveTrigger>
            <InfoIcon className="size-3.5 shrink-0 text-subtle-muted" />
          </Tooltip>
        </BranchAttributeLabel>
        <BranchAttributeValue>
          {branch.sync_with_git ? <CheckIcon className="size-4" /> : <XIcon className="size-4" />}
        </BranchAttributeValue>

        {!branch.is_default && (
          <>
            <BranchAttributeLabel>
              <BoxIcon className="size-3.5" /> Schema differs from default branch
            </BranchAttributeLabel>
            <BranchAttributeValue>
              {branch.schema_differs_from_default_branch ? (
                <CheckIcon className="size-4" />
              ) : (
                <XIcon className="size-4" />
              )}
            </BranchAttributeValue>

            <BranchAttributeLabel>
              <GitCommitIcon className="size-3.5" /> Last rebase
            </BranchAttributeLabel>

            <BranchAttributeValue>
              <DateDisplay date={branch.branched_from} className="text-sm" />
            </BranchAttributeValue>
          </>
        )}
      </CardContent>
    </Card>
  );
}

export function BranchAttributeLabel({
  className,
  ...props
}: React.HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={classNames(
        "flex items-center gap-1.5 truncate text-foreground-muted text-sm",
        className
      )}
      {...props}
    />
  );
}

export function BranchAttributeValue({
  className,
  ...props
}: React.HTMLAttributes<HTMLDivElement>) {
  return <div className={classNames("text-foreground text-sm", className)} {...props} />;
}
