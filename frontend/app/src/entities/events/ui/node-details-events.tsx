import { Button } from "@infrahub/ui";
import React from "react";

import ErrorScreen from "@/shared/components/errors/error-screen";
import NoDataFound from "@/shared/components/errors/no-data-found";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";
import { Link } from "@/shared/components/ui/link";
import { QSP } from "@/shared/config/qsp";

import { useGetEvents } from "@/entities/events/ui/queries/get-events.query";
import { useAppHref } from "@/entities/navigation/ui/routing/use-app-href";
import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import { useNodeLabel } from "@/entities/nodes/object/ui/queries/get-display-label.query";

import { EventCard } from "./event-card";

const MAX_EVENTS = 5;
// The events API refuses a limit above 50.
const MAX_SUB_EVENTS = 50;

export const NodeEvents = ({
  parentId,
  objectId,
  objectKind,
  maxEvent = MAX_EVENTS,
}: {
  parentId?: string;
  objectId?: string;
  objectKind?: string;
  maxEvent?: number;
}) => {
  const href = useAppHref();

  const { isPending, data, error, hasNextPage, fetchNextPage, isFetchingNextPage } = useGetEvents({
    parentIds: parentId ? [parentId] : undefined,
    relatedNodeIds: objectId ? [objectId] : undefined,
    limit: parentId ? MAX_SUB_EVENTS : maxEvent,
  });

  const {
    isPending: isLoadingNodeLabel,
    error: displayLabelError,
    data: displayLabelData,
  } = useNodeLabel({
    objectId,
    kind: objectKind as string,
    enabled: !parentId && !!objectKind,
  });

  const flatData = React.useMemo(() => data?.pages?.flat() ?? [], [data]);

  if (isPending) {
    return <LoadingIndicator className="p-4" message="" />;
  }

  if (error) {
    return <ErrorScreen message={error?.message || displayLabelError?.message} />;
  }

  if (!flatData.length) {
    return <NoDataFound message="No activity found for this object." />;
  }

  const filter = {
    name: "relatedNodeIds__value",
    value: [
      { id: objectId, display_label: displayLabelData ? getNodeLabel(displayLabelData) : objectId },
    ],
  };

  return (
    <div className="flex flex-col gap-2 p-2" data-testid="activities-container">
      {flatData.map((activity) => (
        <EventCard key={activity.id} {...activity} />
      ))}

      {parentId && hasNextPage && (
        <div className="flex items-center justify-center">
          <Button
            variant="outline"
            size="sm"
            isPending={isFetchingNextPage}
            onPress={() => fetchNextPage()}
          >
            Load more sub-activities
          </Button>
        </div>
      )}

      {!parentId && !isLoadingNodeLabel && (
        <div className="flex items-center justify-center">
          <Link
            to={href("/activities", { query: { [QSP.FILTER]: JSON.stringify([filter]) } })}
            className="p-1 text-center text-sm text-foreground-muted"
          >
            View all activities
          </Link>
        </div>
      )}
    </div>
  );
};
