import type { ReactNode } from "react";

import type { ArtifactEvent } from "@/shared/api/graphql/generated/types";
import { Link } from "@/shared/components/ui/link";
import { QSP } from "@/shared/config/qsp";

import {
  ARTIFACT_DEFINITION_KIND,
  ARTIFACT_OBJECT,
} from "@/entities/artifacts/domain/model/artifact";
import { EventAccountLabel } from "@/entities/events/ui/event-account-label";
import { NodeLabel } from "@/entities/nodes/object/ui/node-label";
import { getObjectDetailsUrl } from "@/entities/nodes/object/ui/routing/object-urls";

const ArtifactTitleContent = (props: ArtifactEvent) => {
  return (
    <>
      <Link
        to={getObjectDetailsUrl(ARTIFACT_OBJECT, props.primary_node?.id, [
          { name: QSP.BRANCH, value: props.branch },
        ])}
        className="min-w-0 truncate text-foreground"
      >
        <NodeLabel id={props.primary_node?.id} kind={ARTIFACT_OBJECT} />
      </Link>
      <span className="whitespace-nowrap">from the definition</span>
      <Link
        to={getObjectDetailsUrl(ARTIFACT_DEFINITION_KIND, props.artifact_definition_id, [
          { name: QSP.BRANCH, value: props.branch },
        ])}
        className="min-w-0 truncate text-foreground"
      >
        <NodeLabel id={props.artifact_definition_id} kind={ARTIFACT_DEFINITION_KIND} />
      </Link>
    </>
  );
};

export const ARTIFACT_EVENTS_MAPPING: Record<string, (props: ArtifactEvent) => ReactNode> = {
  "infrahub.artifact.created": (props) => {
    return (
      <div className="flex min-w-0 items-center gap-1 overflow-hidden text-foreground-muted">
        <span className="whitespace-nowrap">created the artifact</span>
        <ArtifactTitleContent {...props} />
      </div>
    );
  },
  "infrahub.artifact.updated": (props) => {
    return (
      <div className="flex min-w-0 items-center gap-1 overflow-hidden text-foreground-muted">
        <span className="whitespace-nowrap">updated the artifact</span>
        <ArtifactTitleContent {...props} />
      </div>
    );
  },
};

export const ArtifactEventTitle = (props: ArtifactEvent) => {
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

      {ARTIFACT_EVENTS_MAPPING[event] && ARTIFACT_EVENTS_MAPPING[event](props)}
    </div>
  );
};
