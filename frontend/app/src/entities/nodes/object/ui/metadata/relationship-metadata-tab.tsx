import { Button } from "@infrahub/ui";
import type React from "react";

import { Icon } from "@/shared/components/display/icon";
import ErrorScreen from "@/shared/components/errors/error-screen";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";
import { LinkTab } from "@/shared/components/ui/link";
import { classNames } from "@/shared/utils/common";

import { FieldMetadataPopover } from "@/entities/nodes/object/ui/metadata/field-metadata-popover";
import { RelationshipMetadataList } from "@/entities/nodes/object/ui/metadata/relationship-metadata-list";
import { useGetRelationshipLineageMetadata } from "@/entities/nodes/object/ui/queries/get-relationship-lineage-metadata.query";
import type { RelationshipSchema } from "@/entities/schema/domain/model/schema";

export interface RelationshipMetadataTabProps {
  objectKind: string;
  objectId: string;
  relationshipSchema: RelationshipSchema;
  to: string;
  scrollIntoViewOnActive?: boolean;
  label: string;
  badge: React.ReactNode;
  children: React.ReactNode;
}

export function RelationshipMetadataTab({
  objectKind,
  objectId,
  relationshipSchema,
  to,
  scrollIntoViewOnActive,
  label,
  badge,
  children,
}: RelationshipMetadataTabProps) {
  return (
    <div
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
        <FieldMetadataPopover
          fieldSchema={relationshipSchema}
          trigger={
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
          }
        >
          <RelationshipLineageMetadataContent
            objectKind={objectKind}
            objectId={objectId}
            relationshipName={relationshipSchema.name}
          />
        </FieldMetadataPopover>
      </span>
    </div>
  );
}

interface RelationshipLineageMetadataContentProps {
  objectKind: string;
  objectId: string;
  relationshipName: string;
}

function RelationshipLineageMetadataContent(props: RelationshipLineageMetadataContentProps) {
  const { data, isPending, error } = useGetRelationshipLineageMetadata(props);

  if (isPending) return <LoadingIndicator className="h-20" />;

  if (error) return <ErrorScreen className="p-4" message={error.message} />;

  return <RelationshipMetadataList lineageMetadata={data} />;
}
