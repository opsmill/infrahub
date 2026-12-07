import { ScrollArea, Spinner } from "@infrahub/ui";
import React from "react";
import { Link } from "react-router";

import { Row } from "@/shared/components/container";
import { Badge } from "@/shared/components/ui/badge";
import { LinkTab } from "@/shared/components/ui/link";
import { classNames } from "@/shared/utils/common";

import type { NodeObject } from "@/entities/nodes/object/domain/model/node";
import { getRelationshipsVisibleInTab } from "@/entities/nodes/object/domain/rules/get-relationships-visible-in-tab";
import { ObjectTaskTab } from "@/entities/nodes/object/ui/object-tabs";
import { getObjectDetailsUrl } from "@/entities/nodes/object/ui/routing/object-urls";
import { useGetRelationshipCount } from "@/entities/nodes/relationships/ui/queries/get-relationship-count.query";
import type { ModelSchema, RelationshipSchema } from "@/entities/schema/domain/model/schema";
import { getRelationshipLabel } from "@/entities/schema/domain/rules/get-relationship-label";
import { isOfKind } from "@/entities/schema/domain/rules/is-of-kind";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";
import { TASK_TARGET } from "@/entities/tasks/domain/model/task";

import { TabCountSwap, TabRevealSlot } from "./metadata";

export type TabReveal = "unfold" | "count-swap";

function TabFrame({
  ref,
  isActive,
  className,
  children,
}: {
  ref: React.Ref<HTMLDivElement>;
  isActive: boolean;
  className?: string;
  children: React.ReactNode;
}) {
  return (
    <div
      ref={ref}
      className={classNames(
        "group/tab relative h-11 shrink-0 items-center border-b-2 px-3 py-2 font-medium text-sm transition-colors duration-150 ease-out has-[a:focus-visible]:ring-2 has-[a:focus-visible]:ring-ring-halo",
        isActive
          ? "border-custom-blue-600 text-custom-blue-600"
          : "border-transparent text-foreground-muted hover:border-border-strong hover:text-foreground has-aria-expanded:border-border-strong has-aria-expanded:text-foreground",
        className
      )}
    >
      {children}
    </div>
  );
}

/** Covers the whole tab from behind, so the button can sit above it: a button cannot sit inside a link. */
function TabLink({
  relationshipName,
  isActive,
  children,
}: {
  relationshipName: string;
  isActive: boolean;
  children: React.ReactNode;
}) {
  const search = new URLSearchParams(window.location.search);
  search.set("relationship", relationshipName);
  return (
    <Link
      to={{ search: `?${search}` }}
      aria-current={isActive ? "page" : undefined}
      className="outline-none after:absolute after:inset-0"
    >
      {children}
    </Link>
  );
}

/** A copy of the relationship tab with the metadata button placed as each version places it. */
function ProtoRelationshipTab({
  objectKind,
  objectId,
  relationshipSchema,
  isActive,
  reveal,
}: {
  objectKind: string;
  objectId: string;
  relationshipSchema: RelationshipSchema;
  isActive: boolean;
  reveal: TabReveal;
}) {
  const { isPending, data: count } = useGetRelationshipCount({
    objectKind,
    objectId,
    relationshipName: relationshipSchema.name,
  });
  const { schema: peerSchema } = useSchema(relationshipSchema.peer);
  const label = getRelationshipLabel(relationshipSchema, peerSchema);
  const relationship = { label, peerKind: relationshipSchema.peer };
  const tabRef = React.useRef<HTMLDivElement>(null);
  const link = (
    <TabLink relationshipName={relationshipSchema.name} isActive={isActive}>
      {label}
    </TabLink>
  );
  const badge = isPending ? (
    <Spinner />
  ) : (
    <Badge className="rounded-full font-medium text-subtle">{count}</Badge>
  );

  switch (reveal) {
    case "unfold":
      return (
        <TabFrame ref={tabRef} isActive={isActive} className="inline-grid">
          <span aria-hidden="true" className="invisible col-start-1 row-start-1 flex items-center">
            {label}
            <span className="w-3.5" />
            <span className="ml-2 flex">{badge}</span>
          </span>
          <span className="col-start-1 row-start-1 flex items-center justify-center">
            {link}
            <TabRevealSlot relationship={relationship} tabRef={tabRef} />
            <span className="ml-2 flex">{badge}</span>
          </span>
        </TabFrame>
      );
    case "count-swap":
      return (
        <TabFrame ref={tabRef} isActive={isActive} className="inline-flex gap-2">
          {link}
          <TabCountSwap relationship={relationship} tabRef={tabRef} count={count} badge={badge} />
        </TabFrame>
      );
    default:
      return null;
  }
}

export function ProtoTabs({
  objectSchema,
  objectData,
  relationshipName,
  reveal,
}: {
  objectSchema: ModelSchema;
  objectData: NodeObject;
  relationshipName: string;
  reveal: TabReveal;
}) {
  const objectId = objectData.id;
  const objectKind = objectData.__typename;
  const relationshipsTabs = getRelationshipsVisibleInTab(objectSchema.relationships ?? []);

  return (
    <ScrollArea scrollX scrollY={false} scrollBarClassName="hidden" className="shrink-0">
      <nav aria-label="Tabs">
        <Row className="items-end gap-4 px-4" data-testid="object-details-tabs">
          <LinkTab to={getObjectDetailsUrl(objectKind, objectId)}>Details</LinkTab>
          {relationshipsTabs.map((tab) => (
            <ProtoRelationshipTab
              key={tab.name}
              objectKind={objectKind}
              objectId={objectId}
              relationshipSchema={tab}
              isActive={tab.name === relationshipName}
              reveal={reveal}
            />
          ))}
          {isOfKind(TASK_TARGET, objectSchema) && (
            <ObjectTaskTab objectKind={objectKind} objectId={objectId} />
          )}
        </Row>
      </nav>
    </ScrollArea>
  );
}
