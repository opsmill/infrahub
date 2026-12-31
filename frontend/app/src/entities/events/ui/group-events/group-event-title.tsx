import type { GroupEvent } from "@/shared/api/graphql/generated/types";
import { Link } from "@/shared/components/ui/link";
import { classNames } from "@/shared/utils/common";

import { EventAccountLabel } from "@/entities/events/ui/event-account-label";
import { NodeLabel } from "@/entities/nodes/object/ui/node-label";
import { useSourceObjectUrls } from "@/entities/nodes/object/ui/routing/object-urls";

const membershipEvents: Record<string, { action: string; preposition: string; limit: number }> = {
  "infrahub.group.member_added": { action: "added", preposition: "in", limit: 3 },
  "infrahub.group.member_removed": { action: "removed", preposition: "from", limit: 5 },
};

function MembershipChange({ event, branch, primary_node, related_nodes }: GroupEvent) {
  const objectUrls = useSourceObjectUrls(branch);
  const change = membershipEvents[event];
  if (!change) return event;
  const remaining = related_nodes.length - change.limit;
  const added = event === "infrahub.group.member_added";

  return (
    <div
      className={
        added
          ? "flex flex-wrap items-center gap-1"
          : "flex min-w-0 items-center gap-1 overflow-hidden"
      }
    >
      <span className="whitespace-nowrap">{change.action}</span>
      <div
        className={classNames(
          "flex min-w-0 items-center gap-1 text-foreground",
          !added && "overflow-hidden"
        )}
      >
        {related_nodes.slice(0, change.limit).map(({ id, kind }) => (
          <Link key={id} to={objectUrls.details(kind, id)} className="max-w-37.5 shrink-0 truncate">
            <NodeLabel id={id} kind={kind} branch={objectUrls.labelBranch} />
          </Link>
        ))}
        {remaining > 0 && (
          <span className="shrink-0 text-foreground-muted italic">(+{remaining})</span>
        )}
      </div>
      <span className="whitespace-nowrap">{change.preposition} group</span>
      <span className={classNames("min-w-0 truncate text-foreground", added && "font-semibold")}>
        <Link to={objectUrls.details(primary_node?.kind ?? "CoreGroup", primary_node?.id)}>
          <NodeLabel
            id={primary_node?.id}
            kind={primary_node?.kind}
            branch={objectUrls.labelBranch}
          />
        </Link>
      </span>
    </div>
  );
}

export const GroupEventTitle = (props: GroupEvent) => {
  const { account_id, occurred_at } = props;

  return (
    <div className="flex w-full flex-wrap items-center gap-1 text-sm">
      {account_id ? (
        <span className="max-w-50 shrink-0 truncate">
          <EventAccountLabel accountId={account_id} occurredAt={occurred_at} />
        </span>
      ) : (
        "-"
      )}

      <div className="min-w-0 text-foreground-muted">
        <MembershipChange {...props} />
      </div>
    </div>
  );
};
