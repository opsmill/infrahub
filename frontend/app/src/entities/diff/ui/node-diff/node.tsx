import { Card, CardContent } from "@infrahub/ui";
import React from "react";
import { Link, useLocation, useParams } from "react-router";

import Accordion from "@/shared/components/display/accordion";
import { Icon } from "@/shared/components/display/icon";
import { Badge } from "@/shared/components/ui/badge";
import { QSP } from "@/shared/config/qsp";
import { classNames } from "@/shared/utils/common";

import type {
  DiffAttribute,
  DiffNode as DiffNodeType,
  DiffRelationship,
  DiffStatus,
} from "@/entities/diff/ui/node-diff/types";
import { DiffBadge } from "@/entities/diff/ui/node-diff/utils";
import { getObjectDetailsUrl } from "@/entities/nodes/object/ui/routing/object-urls";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

import { type DiffCardRow, diffCardRows, type OwnerList } from "./card-rows";
import { DiffNodeAttribute } from "./node-attribute";
import { getNewValue, getPreviousValue } from "./node-property";
import { DiffNodeRelationship } from "./node-relationship";
import { OwnerListGroupRow } from "./owner-list-row";
import { DiffThread } from "./thread";

interface DiffNodeProps {
  node: DiffNodeType;
  sourceBranch: string;
  destinationBranch: string;
}

export function DiffNode({ sourceBranch, destinationBranch, node }: DiffNodeProps) {
  const { "*": branchName } = useParams();
  const { schema } = useSchema(node.kind);
  const { hash } = useLocation();
  const diffNodeRef = React.useRef<HTMLDivElement>(null);

  const isSelectedOnNavigation = hash === `#${node.uuid}`;
  const rows = diffCardRows({ node, relationshipSchemas: schema?.relationships ?? [] });

  React.useEffect(() => {
    if (isSelectedOnNavigation && diffNodeRef?.current) {
      diffNodeRef.current.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  }, [hash]);

  return (
    <Card
      ref={diffNodeRef}
      id={node.uuid}
      // content-visibility skips layout/paint for offscreen cards; the intrinsic
      // size (collapsed card height) keeps scrollbar and anchor positions stable
      className={classNames(
        // biome-ignore lint/nursery/noTailwindArbitraryValue: no-utility: content-visibility and contain-intrinsic-size have no Tailwind utility or theme namespace
        "[contain-intrinsic-size:auto_68px] [content-visibility:auto]",
        isSelectedOnNavigation && "ring-2 ring-custom-blue-500"
      )}
    >
      {(!!node.attributes?.length || !!node.relationships?.length) && (
        <CardContent>
          <Accordion
            defaultOpen={isSelectedOnNavigation}
            title={
              <div className="group flex items-center gap-2 py-2 pr-2 text-xs">
                <DiffBadge status={node.status} hasConflicts={node.contains_conflict} />
                <Badge variant="white">
                  {schema?.namespace && (
                    <span className="text-foreground-muted">
                      {schema.namespace} <span className="mx-2">›</span>
                    </span>
                  )}
                  {schema?.label || schema?.name || node.kind}
                </Badge>
                <Link
                  to={getObjectDetailsUrl(node.kind, node.uuid, [
                    { name: QSP.BRANCH, value: destinationBranch },
                  ])}
                  className="px-2 py-1 font-medium text-foreground hover:text-accent hover:underline"
                  onClick={(e) => e.stopPropagation()}
                >
                  {node.label}
                </Link>

                {!branchName && node.path_identifier && <DiffThread path={node.path_identifier} />}
              </div>
            }
            className="rounded-md border bg-content-strong dark:bg-white/5"
          >
            <div className="divide-y border-t bg-content">
              <div className="grid grid-cols-3 pl-8">
                <Badge variant="green" className="col-start-2 col-end-3 bg-transparent">
                  <Icon icon="mdi:layers-triple" className="mr-1" /> {sourceBranch}
                </Badge>

                <Badge variant="blue" className="bg-transparent">
                  <Icon icon="mdi:layers-triple" className="mr-1" /> {destinationBranch}
                </Badge>
              </div>

              {rows.map((row) => (
                <CardRow key={rowKey(row)} row={row} status={node.status} />
              ))}
            </div>
          </Accordion>
        </CardContent>
      )}
    </Card>
  );
}

function rowKey(row: DiffCardRow) {
  switch (row.shows) {
    case "object-metadata":
      return "object-metadata";
    case "attribute":
      return `attribute-${row.attribute.name}`;
    case "relationship":
      return `relationship-${row.relationship.name}`;
    case "field-lists":
      return `lists-${row.field}`;
  }
}

interface CardRowProps {
  row: DiffCardRow;
  status: DiffStatus;
}

function CardRow({ row, status }: CardRowProps) {
  switch (row.shows) {
    case "object-metadata":
      return <OwnerListGroupRow title="Object metadata" lists={row.lists} status={status} />;
    case "attribute":
      return <AttributeRow attribute={row.attribute} fieldLists={row.fieldLists} status={status} />;
    case "relationship":
      return (
        <RelationshipRow
          relationship={row.relationship}
          fieldLists={row.fieldLists}
          status={status}
        />
      );
    case "field-lists":
      return <OwnerListGroupRow title={row.title} lists={row.lists} status={status} />;
  }
}

interface AttributeRowProps {
  attribute: DiffAttribute;
  fieldLists: OwnerList[];
  status: DiffStatus;
}

function AttributeRow({ attribute, fieldLists, status }: AttributeRowProps) {
  const valueProperty = attribute.properties.find(
    ({ property_type }) => property_type === "HAS_VALUE"
  );
  const value = valueProperty && { ...valueProperty, conflict: attribute.conflict };

  return (
    <DiffNodeAttribute
      attribute={attribute}
      status={status}
      fieldLists={fieldLists}
      previousValue={value && getPreviousValue(value)}
      newValue={value && getNewValue(value)}
    />
  );
}

interface RelationshipRowProps {
  relationship: DiffRelationship;
  fieldLists: OwnerList[];
  status: DiffStatus;
}

// A relationship of cardinality one shows its peer as the value of a row, like an attribute.
function RelationshipRow({ relationship, fieldLists, status }: RelationshipRowProps) {
  const element = relationship.elements[0];
  if (relationship.cardinality !== "ONE" || !element) {
    return (
      <DiffNodeRelationship relationship={relationship} fieldLists={fieldLists} status={status} />
    );
  }

  const attribute: DiffAttribute = {
    uuid: element.peer_id,
    name: relationship.name,
    contains_conflict: relationship.contains_conflict,
    properties: element.properties,
    conflict: element.conflict,
    path_identifier: element.path_identifier,
  };
  const value = {
    previous_value: element.conflict?.base_branch_label,
    new_value: element.peer_label,
    conflict: element.conflict,
  };

  return (
    <DiffNodeAttribute
      attribute={attribute}
      status={status}
      fieldLists={fieldLists}
      previousValue={getPreviousValue(value)}
      newValue={getNewValue(value)}
    />
  );
}
