import type { ReactElement } from "react";

import type { StandardEvent } from "@/shared/api/graphql/generated/types";
import { Link } from "@/shared/components/ui/link";
import { QSP } from "@/shared/config/qsp";

import { EventAccountLabel } from "@/entities/events/ui/event-account-label";
import { getObjectDetailsUrl } from "@/entities/nodes/object/ui/routing/object-urls";

export const STANDARD_EVENTS_MAPPING: Record<string, (props: StandardEvent) => ReactElement> = {
  "infrahub.schema.update": () => {
    return <div className="flex flex-wrap items-center gap-1">updated the schema</div>;
  },
  "infrahub.repository.update_commit": (props) => {
    return (
      <div className="flex flex-wrap items-center gap-1">
        updated the commit
        <span className="text-foreground">{props.payload?.commit}</span>
        from repository
        <Link
          className="text-foreground"
          to={getObjectDetailsUrl("CoreRepository", props.payload?.repository_id, [
            { name: QSP.BRANCH, value: props.payload?.context?.branch?.name },
          ])}
        >
          {props.payload?.repository_name}
        </Link>
      </div>
    );
  },
};

export const StandardEventTitle = (props: StandardEvent) => {
  const { event, account_id, occurred_at } = props;

  return (
    <div className="flex flex-wrap items-center gap-1 text-sm">
      <EventAccountLabel accountId={account_id} occurredAt={occurred_at} />

      <div className="text-foreground-muted">
        {STANDARD_EVENTS_MAPPING[event] && STANDARD_EVENTS_MAPPING[event](props)}

        {!STANDARD_EVENTS_MAPPING[event] && event}
      </div>
    </div>
  );
};
