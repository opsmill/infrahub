import type { ReactElement } from "react";

import type { GroupEvent } from "@/shared/api/graphql/generated/types";
import { Link } from "@/shared/components/ui/link";

import { EventAccountLabel } from "@/entities/events/ui/event-account-label";
import { NodeLabel } from "@/entities/nodes/object/ui/node-label";
import { useObjectUrls } from "@/entities/nodes/object/ui/routing/object-urls";

const GROUP_MEMBERSTO_DISPLAY = 3;

export const GROUP_EVENTS_MAPPING: Record<
  string,
  (props: GroupEvent, objectUrls: ReturnType<typeof useObjectUrls>) => ReactElement
> = {
  "infrahub.group.member_added": (props, objectUrls) => {
    return (
      <div className="flex flex-wrap items-center gap-1">
        <span>added</span>
        <div className="flex min-w-0 items-center gap-1 text-foreground">
          {props.related_nodes.slice(0, GROUP_MEMBERSTO_DISPLAY).map(({ id, kind }) => {
            return (
              <Link
                key={id}
                to={objectUrls.details(kind, id, { sourceBranch: props.branch })}
                className="max-w-37.5 shrink-0 truncate"
              >
                <NodeLabel key={id} id={id} kind={kind} branch={props.branch} />
              </Link>
            );
          })}
          {props.related_nodes.slice(GROUP_MEMBERSTO_DISPLAY).length > 0 && (
            <span className="shrink-0 text-foreground-muted italic">
              (+{props.related_nodes.slice(GROUP_MEMBERSTO_DISPLAY).length})
            </span>
          )}
        </div>
        <span>in group</span>
        <span className="min-w-0 truncate font-semibold text-foreground">
          <Link
            key={props.primary_node?.id}
            to={objectUrls.details(
              props.primary_node?.kind ?? "CoreGroup",
              props.primary_node?.id,
              { sourceBranch: props.branch }
            )}
          >
            <NodeLabel
              key={props.primary_node?.id}
              id={props.primary_node?.id}
              kind={props.primary_node?.kind}
              branch={props.branch}
            />
          </Link>
        </span>
      </div>
    );
  },
  "infrahub.group.member_removed": (props, objectUrls) => {
    return (
      <div className="flex min-w-0 items-center gap-1 overflow-hidden">
        <span className="whitespace-nowrap">removed</span>
        <div className="flex min-w-0 items-center gap-1 overflow-hidden text-foreground">
          {props.related_nodes.slice(0, 5).map(({ id, kind }) => {
            return (
              <Link
                key={id}
                to={objectUrls.details(kind, id, { sourceBranch: props.branch })}
                className="max-w-37.5 shrink-0 truncate"
              >
                <NodeLabel key={id} id={id} kind={kind} branch={props.branch} />
              </Link>
            );
          })}
          {props.related_nodes.slice(6).length > 0 && (
            <span className="shrink-0 text-foreground-muted italic">
              (+{props.related_nodes.slice(6).length})
            </span>
          )}
        </div>
        <span className="whitespace-nowrap">from group</span>
        <span className="min-w-0 truncate text-foreground">
          <Link
            key={props.primary_node?.id}
            to={objectUrls.details(
              props.primary_node?.kind ?? "CoreGroup",
              props.primary_node?.id,
              { sourceBranch: props.branch }
            )}
          >
            <NodeLabel
              key={props.primary_node?.id}
              id={props.primary_node?.id}
              kind={props.primary_node?.kind}
              branch={props.branch}
            />
          </Link>
        </span>
      </div>
    );
  },
};

export const GroupEventTitle = (props: GroupEvent) => {
  const objectUrls = useObjectUrls();
  const { event, account_id, occurred_at } = props;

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
        {GROUP_EVENTS_MAPPING[event] && GROUP_EVENTS_MAPPING[event](props, objectUrls)}

        {!GROUP_EVENTS_MAPPING[event] && event}
      </div>
    </div>
  );
};
