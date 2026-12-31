import { Breadcrumb, Button, MenuTrigger, Popover } from "@infrahub/ui";
import { ChevronsUpDownIcon } from "lucide-react";
import { Link, useLocation, useParams } from "react-router";

import { Col, Row } from "@/shared/components/container";

import type { NodeCore } from "@/entities/nodes/object/domain/model/node";
import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import { ObjectAutocomplete } from "@/entities/nodes/object/ui/object-autocomplete";
import { ObjectRelationshipList } from "@/entities/nodes/object/ui/object-relationship-list";
import {
  getObjectDetailsTabSegment,
  useObjectUrls,
} from "@/entities/nodes/object/ui/routing/object-urls";
import type { GetRelationshipsParams } from "@/entities/nodes/relationships/domain/use-cases/get-relationships";
import type { RelationshipSchema } from "@/entities/schema/domain/model/schema";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

export function BreadcrumbItemObject({
  node,
  autocompleteObjectKind,
  parentRelationshipSchema,
  parentId,
  filterQuery,
}: {
  node: NodeCore;
  autocompleteObjectKind?: string;
  parentId?: string;
  parentRelationshipSchema?: RelationshipSchema;
  filterQuery?: GetRelationshipsParams["filterQuery"];
}) {
  const objectUrls = useObjectUrls();
  const { schema } = useSchema(node.__typename);
  const { objectId } = useParams();
  const { pathname } = useLocation();
  const tabSegment =
    objectId === node.id ? getObjectDetailsTabSegment(pathname, objectId) : undefined;
  const getItemHref = (item: NodeCore) =>
    objectUrls.details(item.__typename, item.id, {
      tab: item.__typename === node.__typename ? tabSegment : undefined,
    });

  const { schema: parentSchema } = useSchema(parentRelationshipSchema?.peer);
  const parentToChildRelationshipSchema = parentRelationshipSchema
    ? parentSchema?.relationships?.find((rel) => {
        if (rel.identifier !== parentRelationshipSchema.identifier) return false;

        switch (rel.direction) {
          case "bidirectional":
            return parentRelationshipSchema.direction === "bidirectional";
          case "inbound":
            return parentRelationshipSchema.direction === "outbound";
          case "outbound":
            return parentRelationshipSchema.direction === "inbound";
          default:
            return false;
        }
      })
    : null;
  const { schema: parentToChildSchema, isGeneric: isGenericParentToChild } = useSchema(
    parentToChildRelationshipSchema?.peer
  ); // TO FIX: https://github.com/opsmill/infrahub/issues/7748, generic on hierarchy do not have parent__ids filter

  return (
    <Breadcrumb>
      <Row className="items-end gap-0.5 pr-1 pl-2">
        <Col className="gap-0 py-0.5">
          <Link
            to={objectUrls.details(node.__typename)}
            className="truncate text-xs leading-3.5 text-foreground-muted hover:underline"
          >
            {schema?.label}
          </Link>

          <Link
            to={objectUrls.details(node.__typename, node.id)}
            className="truncate text-sm leading-4 font-medium hover:underline"
          >
            {getNodeLabel(node)}
          </Link>
        </Col>

        <MenuTrigger>
          <Button
            variant="ghost"
            className="size-5 p-0"
            aria-label={`Select a different ${schema?.label ?? "object"}`}
          >
            <ChevronsUpDownIcon className="size-3.5" />
          </Button>

          <Popover>
            {parentRelationshipSchema &&
            parentId &&
            parentToChildRelationshipSchema?.kind === "Hierarchy" &&
            isGenericParentToChild &&
            !parentToChildSchema.hierarchical ? (
              <ObjectRelationshipList
                className="max-h-58"
                parentKind={parentRelationshipSchema.peer}
                parentId={parentId}
                relationshipName={parentToChildRelationshipSchema.name}
                relationshipSchema={parentToChildSchema}
                getItemHref={getItemHref}
              />
            ) : (
              <ObjectAutocomplete
                className="max-h-58"
                getItemHref={getItemHref}
                {...(parentRelationshipSchema && parentToChildRelationshipSchema && parentId
                  ? {
                      objectKind: parentToChildRelationshipSchema.peer,
                      filterQuery: {
                        [`${parentRelationshipSchema.name}__ids`]: [parentId],
                        ...filterQuery,
                      },
                    }
                  : {
                      objectKind: autocompleteObjectKind ?? node.__typename,
                      filterQuery,
                    })}
              />
            )}
          </Popover>
        </MenuTrigger>
      </Row>
    </Breadcrumb>
  );
}
