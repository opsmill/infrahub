import { ScrollArea, Spinner } from "@infrahub/ui";

import { Row } from "@/shared/components/container";
import { Badge } from "@/shared/components/ui/badge";
import { LinkTab } from "@/shared/components/ui/link";
import { classNames } from "@/shared/utils/common";

import type { NodeObject } from "@/entities/nodes/object/domain/model/node";
import { getRelationshipsVisibleInTab } from "@/entities/nodes/object/domain/rules/get-relationships-visible-in-tab";
import { ObjectTaskTab, RelationshipTab } from "@/entities/nodes/object/ui/object-tabs";
import { getObjectDetailsUrl } from "@/entities/nodes/object/ui/routing/object-urls";
import { useGetRelationshipCount } from "@/entities/nodes/relationships/ui/queries/get-relationship-count.query";
import type { ModelSchema, RelationshipSchema } from "@/entities/schema/domain/model/schema";
import { getRelationshipLabel } from "@/entities/schema/domain/rules/get-relationship-label";
import { isOfKind } from "@/entities/schema/domain/rules/is-of-kind";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";
import { TASK_TARGET } from "@/entities/tasks/domain/model/task";

import { TabInfoButton } from "./metadata";

/** The active look of the real tab; the prototype route cannot match the tab's own link. */
function ActiveRelationshipTab({
  objectKind,
  objectId,
  relationshipSchema,
  withInfo,
}: {
  objectKind: string;
  objectId: string;
  relationshipSchema: RelationshipSchema;
  withInfo: boolean;
}) {
  const { isPending, data: count } = useGetRelationshipCount({
    objectKind,
    objectId,
    relationshipName: relationshipSchema.name,
  });
  const { schema: peerSchema } = useSchema(relationshipSchema.peer);
  const label = getRelationshipLabel(relationshipSchema, peerSchema);

  return (
    <div
      aria-current="page"
      className={classNames(
        "inline-flex h-11 items-center gap-2 border-custom-blue-600 border-b-2 px-3 py-2 font-medium text-custom-blue-600 text-sm",
        withInfo && "pr-2"
      )}
    >
      {label}
      {isPending ? (
        <Spinner />
      ) : (
        <Badge className="rounded-full font-medium text-subtle">{count}</Badge>
      )}
      {withInfo && <TabInfoButton relationship={{ label, peerKind: relationshipSchema.peer }} />}
    </div>
  );
}

export function ProtoTabs({
  objectSchema,
  objectData,
  relationshipName,
  withInfo,
}: {
  objectSchema: ModelSchema;
  objectData: NodeObject;
  relationshipName: string;
  withInfo: boolean;
}) {
  const objectId = objectData.id;
  const objectKind = objectData.__typename;
  const relationshipsTabs = getRelationshipsVisibleInTab(objectSchema.relationships ?? []);

  return (
    <ScrollArea scrollX scrollY={false} scrollBarClassName="hidden" className="shrink-0">
      <nav aria-label="Tabs">
        <Row className="items-end gap-4 px-4" data-testid="object-details-tabs">
          <LinkTab to={getObjectDetailsUrl(objectKind, objectId)}>Details</LinkTab>
          {relationshipsTabs.map((tab) =>
            tab.name === relationshipName ? (
              <ActiveRelationshipTab
                key={tab.name}
                objectKind={objectKind}
                objectId={objectId}
                relationshipSchema={tab}
                withInfo={withInfo}
              />
            ) : (
              <RelationshipTab
                key={tab.name}
                objectKind={objectKind}
                objectId={objectId}
                relationshipSchema={tab}
              />
            )
          )}
          {isOfKind(TASK_TARGET, objectSchema) && (
            <ObjectTaskTab objectKind={objectKind} objectId={objectId} />
          )}
        </Row>
      </nav>
    </ScrollArea>
  );
}
