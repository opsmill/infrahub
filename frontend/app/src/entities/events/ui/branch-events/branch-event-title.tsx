import type { ReactNode } from "react";

import type {
  BranchCreatedEvent,
  BranchDeletedEvent,
  BranchMergedEvent,
  BranchRebasedEvent,
} from "@/shared/api/graphql/generated/types";
import { Link } from "@/shared/components/ui/link";

import { useBranchUrls } from "@/entities/branches/ui/routing/branch-urls";
import { EventAccountLabel } from "@/entities/events/ui/event-account-label";

export const BRANCH_EVENTS_MAPPING: Record<
  string,
  (props: any, branchUrls: ReturnType<typeof useBranchUrls>) => ReactNode
> = {
  "infrahub.branch.created": (props: BranchCreatedEvent, branchUrls) => (
    <div className="flex min-w-0 items-center gap-1 text-foreground-muted">
      <span className="whitespace-nowrap">created the branch</span>
      <Link
        to={branchUrls.details(props.created_branch)}
        className="min-w-0 truncate text-foreground"
      >
        {props.created_branch ?? "-"}
      </Link>
    </div>
  ),
  "infrahub.branch.rebased": (props: BranchRebasedEvent, branchUrls) => (
    <div className="flex min-w-0 items-center gap-1 text-foreground-muted">
      <span className="whitespace-nowrap">rebased the branch</span>
      <Link
        to={branchUrls.details(props.rebased_branch)}
        className="min-w-0 truncate text-foreground"
      >
        {props.rebased_branch ?? "-"}
      </Link>
    </div>
  ),
  "infrahub.branch.merged": (props: BranchMergedEvent) => (
    <div className="flex min-w-0 items-center gap-1 text-foreground-muted">
      <span className="whitespace-nowrap">merged the branch</span>
      <span className="min-w-0 truncate text-foreground">{props.source_branch ?? "-"}</span>
    </div>
  ),
  "infrahub.branch.deleted": (props: BranchDeletedEvent) => (
    <div className="flex min-w-0 items-center gap-1 text-foreground-muted">
      <span className="whitespace-nowrap">deleted the branch</span>
      <span className="min-w-0 truncate text-foreground">{props.deleted_branch ?? "-"}</span>
    </div>
  ),
};

export const BranchEventTitle = (props: any) => {
  const branchUrls = useBranchUrls();
  const { event, account_id, occurred_at } = props;

  return (
    <div className="flex w-full min-w-0 items-center gap-1 overflow-hidden text-sm">
      {account_id ? (
        <span className="max-w-50 shrink-0 truncate">
          <EventAccountLabel accountId={account_id} occurredAt={occurred_at} />
        </span>
      ) : (
        "-"
      )}

      {BRANCH_EVENTS_MAPPING[event] && BRANCH_EVENTS_MAPPING[event](props, branchUrls)}
    </div>
  );
};
