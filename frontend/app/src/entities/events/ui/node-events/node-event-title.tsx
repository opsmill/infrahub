import { useAtomValue } from "jotai";

import type { NodeMutatedEvent } from "@/shared/api/graphql/generated/types";
import { Link } from "@/shared/components/ui/link";
import { QSP } from "@/shared/config/qsp";

import { EventAccountLabel } from "@/entities/events/ui/event-account-label";
import { NODE_EVENTS_MAPPING } from "@/entities/events/ui/node-events/constants";
import { getObjectDetailsUrl } from "@/entities/nodes/object/ui/routing/object-urls";
import { schemaKindLabelState } from "@/entities/schema/stores/schemaKindLabel.atom";

const NodeEventTitleContent = ({ primary_node, event, payload, branch }: NodeMutatedEvent) => {
  const displayLabel = payload.data.changelog?.display_label;

  if (!primary_node?.id || !primary_node?.kind) {
    return "-";
  }

  if (event.includes("deleted")) {
    return <span>{displayLabel ?? primary_node.id}</span>;
  }

  return (
    <Link
      to={getObjectDetailsUrl(primary_node.kind, primary_node.id, [
        { name: QSP.BRANCH, value: branch },
      ])}
      className="min-w-0 flex-1 cursor-pointer truncate rounded-md"
    >
      {displayLabel ?? primary_node.id}
    </Link>
  );
};

export const NodeEventTitle = (props: NodeMutatedEvent) => {
  const schemaLabels = useAtomValue(schemaKindLabelState);

  const { event, account_id, occurred_at, payload } = props;

  return (
    <div className="flex w-full min-w-0 items-center gap-1 overflow-hidden text-sm">
      {account_id ? (
        <span className="max-w-50 shrink-0 truncate">
          <EventAccountLabel accountId={account_id} occurredAt={occurred_at} />
        </span>
      ) : (
        "-"
      )}

      <span className="whitespace-nowrap text-foreground-muted">
        {NODE_EVENTS_MAPPING[event] ?? event}
      </span>

      <div className="whitespace-nowrap text-foreground-muted">
        {schemaLabels[payload.data.node_kind] ?? "-"}
      </div>

      <NodeEventTitleContent {...props} />
    </div>
  );
};
