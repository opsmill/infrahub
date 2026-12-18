import { Button, Popover, PopoverTrigger } from "@infrahub/ui";
import type { UseQueryResult } from "@tanstack/react-query";
import React from "react";

import { Icon } from "@/shared/components/display/icon";
import ErrorScreen from "@/shared/components/errors/error-screen";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";
import { LinkTab } from "@/shared/components/ui/link";
import { classNames } from "@/shared/utils/common";

import type { DataLineage } from "@/entities/nodes/object/domain/model/node-metadata";
import { FieldMetadataHeader } from "@/entities/nodes/object/ui/metadata/field-metadata-popover";
import { RelationshipMetadataList } from "@/entities/nodes/object/ui/metadata/relationship-metadata-list";
import { useGetRelationshipLineage } from "@/entities/nodes/object/ui/queries/get-relationship-lineage.query";

export interface RelationshipMetadataTabProps {
  objectKind: string;
  objectId: string;
  relationshipName: string;
  to: string;
  scrollIntoViewOnActive?: boolean;
  label: string;
  badge: React.ReactNode;
  children: React.ReactNode;
}

export function RelationshipMetadataTab({
  objectKind,
  objectId,
  relationshipName,
  to,
  scrollIntoViewOnActive,
  label,
  badge,
  children,
}: RelationshipMetadataTabProps) {
  const tabRef = React.useRef<HTMLDivElement>(null);
  // Starts on hover or focus, so the owners have usually arrived when the popover opens.
  const [shouldLoadLineage, setShouldLoadLineage] = React.useState(false);
  const startLoadingLineage = () => setShouldLoadLineage(true);
  // A touch screen shows no info button, so a tap must not load owners that no one views.
  const startLoadingLineageOnHover = (event: React.PointerEvent) => {
    if (event.pointerType === "touch") return;
    startLoadingLineage();
  };
  const lineageQuery = useGetRelationshipLineage(
    { objectKind, objectId, relationshipName },
    { enabled: shouldLoadLineage }
  );
  // Failed requests are not retried, so opening the popover again is how a user retries one.
  const reloadLineageAfterError = (isOpen: boolean) => {
    if (isOpen && lineageQuery.isError) lineageQuery.refetch();
  };

  return (
    <div
      ref={tabRef}
      onPointerEnter={startLoadingLineageOnHover}
      onFocus={startLoadingLineage}
      className={classNames(
        "group/tab relative shrink-0",
        // The button covers the link, so the box keeps the hover look of an inactive tab.
        "hover:[&>a:not([aria-current])]:border-border-strong hover:[&>a:not([aria-current])]:text-foreground",
        "has-aria-expanded:[&>a:not([aria-current])]:border-border-strong has-aria-expanded:[&>a:not([aria-current])]:text-foreground"
      )}
    >
      <LinkTab to={to} scrollIntoViewOnActive={scrollIntoViewOnActive}>
        {children}
        <span
          className={classNames(
            "flex transition duration-150 ease-in motion-reduce:transition-none",
            "group-hover/tab:scale-75 group-hover/tab:opacity-0 group-hover/tab:duration-250 group-hover/tab:ease-out",
            "group-has-focus-visible/tab:scale-75 group-has-focus-visible/tab:opacity-0",
            "group-has-aria-expanded/tab:scale-75 group-has-aria-expanded/tab:opacity-0"
          )}
        >
          {badge}
        </span>
      </LinkTab>

      {/* Lets a click beside the button reach the tab link under it. */}
      <span className="pointer-events-none absolute inset-y-0 right-3 grid place-items-center [@media(hover:none)]:hidden">
        {/* Sizes the cell to the count, so the button is centered on it. */}
        <span aria-hidden="true" className="invisible col-start-1 row-start-1 flex">
          {badge}
        </span>
        <PopoverTrigger onOpenChange={reloadLineageAfterError}>
          <Button
            variant="ghost"
            size="xxs"
            aria-label={`View ${label} metadata`}
            className={classNames(
              "pointer-events-auto col-start-1 row-start-1 size-5 h-5 rounded-sm px-0 text-foreground",
              "group-has-[>a[aria-current]]/tab:text-custom-blue-600 data-hovered:bg-transparent data-pressed:bg-transparent",
              "scale-50 opacity-0 transition duration-150 ease-in motion-reduce:transition-none",
              "group-hover/tab:scale-100 group-hover/tab:opacity-100 group-hover/tab:duration-250 group-hover/tab:ease-out",
              "group-has-focus-visible/tab:scale-100 group-has-focus-visible/tab:opacity-100",
              "group-has-aria-expanded/tab:scale-100 group-has-aria-expanded/tab:opacity-100"
            )}
          >
            <Icon icon="mdi:information-slab-circle-outline" className="text-base" />
          </Button>
          <Popover
            triggerRef={tabRef}
            placement="bottom start"
            data-testid="metadata-tooltip"
            className="w-80 overflow-y-auto"
          >
            <FieldMetadataHeader title={label} />
            <RelationshipLineageContent lineageQuery={lineageQuery} />
          </Popover>
        </PopoverTrigger>
      </span>
    </div>
  );
}

function RelationshipLineageContent({
  lineageQuery: { data, error },
}: {
  lineageQuery: UseQueryResult<DataLineage>;
}) {
  // The query stays mounted with the tab, so a failed refetch must not hide owners already loaded.
  if (data) return <RelationshipMetadataList lineage={data} />;
  if (error) return <ErrorScreen className="p-4" message={error.message} />;

  return <LoadingIndicator className="h-20" />;
}
