import type { ReactNode } from "react";

import { EventAccountLabel } from "@/entities/events/ui/event-account-label";
import {
  PROPOSED_CHANGE_APPROVALS_REVOKED,
  PROPOSED_CHANGE_THREAD,
} from "@/entities/proposed-changes/domain/model/proposed-change-events";

import { ProposedChangeThreadEvent } from "./proposed-change-thread-event";

export const PROPOSED_CHANGE_EVENTS_MAPPING: Record<string, () => ReactNode> = {
  "infrahub.proposed_change.merged": () => {
    return <div className="text-foreground-muted">merged the proposed change</div>;
  },
  "infrahub.proposed_change.review_requested": () => {
    return <div className="text-foreground-muted">requested a review</div>;
  },
  "infrahub.proposed_change.approved": () => {
    return <div className="text-foreground-muted">approved the proposed change</div>;
  },
  "infrahub.proposed_change.rejected": () => {
    return <div className="text-foreground-muted">rejected the proposed change</div>;
  },
  "infrahub.proposed_change.approval_revoked": () => {
    return <div className="text-foreground-muted">canceled the approval</div>;
  },
  "infrahub.proposed_change.rejection_revoked": () => {
    return <div className="text-foreground-muted">canceled the rejection</div>;
  },
};

type Event = keyof typeof PROPOSED_CHANGE_EVENTS_MAPPING | typeof PROPOSED_CHANGE_THREAD;

interface ProposedChangeEventTitleProps {
  event: Event;
  account_id?: string | null;
  occurred_at: string;
  related_nodes?: Array<{ id: string }>;
}

export const ProposedChangeEventTitle = (props: ProposedChangeEventTitleProps) => {
  const { event, account_id, occurred_at } = props;

  if (event === PROPOSED_CHANGE_APPROVALS_REVOKED) {
    return (
      <div className="text-foreground-muted">
        Changes occurred in the source branch, approval revoked
      </div>
    );
  }

  if (event === PROPOSED_CHANGE_THREAD && props.related_nodes?.[0]?.id) {
    return (
      <div className="flex flex-col gap-2">
        <div className="flex gap-1 text-sm">
          <EventAccountLabel accountId={account_id} occurredAt={occurred_at} />{" "}
          <span className="text-foreground-muted">created a thread</span>
        </div>

        <ProposedChangeThreadEvent id={props.related_nodes?.[0].id} />
      </div>
    );
  }

  return (
    <div className="flex flex-wrap items-center gap-1 text-sm">
      <EventAccountLabel accountId={account_id} occurredAt={occurred_at} />

      {PROPOSED_CHANGE_EVENTS_MAPPING[event] && PROPOSED_CHANGE_EVENTS_MAPPING[event]()}
    </div>
  );
};
