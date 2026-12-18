import { Card, CardContent } from "@infrahub/ui";
import { useEffect, useRef } from "react";
import { Link, useLocation, useParams } from "react-router";

import Accordion from "@/shared/components/display/accordion";
import { Icon } from "@/shared/components/display/icon";
import { Badge } from "@/shared/components/ui/badge";
import { QSP } from "@/shared/config/qsp";
import { classNames } from "@/shared/utils/common";

import type { DiffNode as DiffNodeType, PropertyType } from "@/entities/diff/ui/node-diff/types";
import { DiffBadge } from "@/entities/diff/ui/node-diff/utils";
import { getObjectDetailsUrl } from "@/entities/nodes/object/ui/routing/object-urls";
import { getRelationshipLabel } from "@/entities/schema/domain/rules/get-relationship-label";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

import { DiffMetadataListsRow } from "./metadata-list-row";
import { nodeMetadataListsOf } from "./metadata-lists";
import { DiffNodeAttribute } from "./node-attribute";
import { getNewValue, getPreviousValue } from "./node-property";
import { DiffNodeRelationship } from "./node-relationship";
import { DiffThread } from "./thread";

type DiffNodeProps = {
  node: DiffNodeType;
  sourceBranch: string;
  destinationBranch: string;
};

export const DiffNode = ({ sourceBranch, destinationBranch, node }: DiffNodeProps) => {
  const { "*": branchName } = useParams();
  const { schema } = useSchema(node.kind);
  const { hash } = useLocation();
  const diffNodeRef = useRef<HTMLDivElement>(null);

  const isSelectedOnNavigation = hash === `#${node.uuid}`;

  const { objectLists, fieldLists, attributes } = nodeMetadataListsOf(node);
  const fieldsWithRows = new Set([
    ...attributes.map(({ name }) => name),
    ...node.relationships.map(({ name }) => name),
  ]);
  const relationshipSchemas = new Map(
    (schema?.relationships ?? []).map((relationship) => [relationship.name, relationship])
  );
  const listsWithoutRow = [...fieldLists].filter(([field]) => !fieldsWithRows.has(field));

  useEffect(() => {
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

              {objectLists.length > 0 && (
                <DiffMetadataListsRow
                  title="Object metadata"
                  lists={objectLists}
                  status={node.status}
                />
              )}

              {attributes.map((attribute: any, index: number) => {
                const valueProperty = attribute.properties.find(
                  ({ property_type }) => property_type === "HAS_VALUE"
                );

                return (
                  <DiffNodeAttribute
                    key={index}
                    attribute={attribute}
                    status={node.status}
                    metadataLists={fieldLists.get(attribute.name)}
                    previousValue={getPreviousValue({
                      ...valueProperty,
                      conflict: attribute.conflict,
                    })}
                    newValue={getNewValue({
                      ...valueProperty,
                      conflict: attribute.conflict,
                    })}
                  />
                );
              })}

              {listsWithoutRow
                .filter(([field]) => !relationshipSchemas.has(field))
                .map(([field, lists]) => (
                  <DiffMetadataListsRow
                    key={field}
                    title={field}
                    lists={lists}
                    status={node.status}
                  />
                ))}

              {node.relationships.map((relationship: any, index: number) => {
                if (relationship.cardinality === "ONE") {
                  const element = relationship.elements[0];

                  const attribute = {
                    name: relationship.name,
                    contains_conflict: relationship.contains_conflict,
                    properties: element.properties,
                    conflict: element.conflict,
                    path_identifier: element.path_identifier,
                    uuid: element.uuid,
                  };

                  const valueProperty = {
                    conflict: element.conflict,
                    new_value: element.peer_label,
                    path_identifier: element.path_identifier,
                    previous_value: element.conflict?.base_branch_label,
                    property_type: "HAS_VALUE" as PropertyType,
                    last_changed_at: element.last_changed_at,
                    status: element.status,
                  };

                  return (
                    <DiffNodeAttribute
                      key={index}
                      attribute={attribute}
                      status={node.status}
                      metadataLists={fieldLists.get(relationship.name)}
                      previousValue={getPreviousValue({
                        ...valueProperty,
                        conflict: attribute.conflict,
                      })}
                      newValue={getNewValue({
                        ...valueProperty,
                        conflict: attribute.conflict,
                      })}
                    />
                  );
                }

                return (
                  <DiffNodeRelationship
                    key={index}
                    relationship={relationship}
                    status={node.status}
                    metadataLists={fieldLists.get(relationship.name)}
                  />
                );
              })}

              {listsWithoutRow.flatMap(([field, lists]) => {
                const relationshipSchema = relationshipSchemas.get(field);
                if (!relationshipSchema) return [];

                return (
                  <DiffMetadataListsRow
                    key={field}
                    title={getRelationshipLabel(relationshipSchema)}
                    lists={lists}
                    status={node.status}
                  />
                );
              })}
            </div>
          </Accordion>
        </CardContent>
      )}
    </Card>
  );
};
