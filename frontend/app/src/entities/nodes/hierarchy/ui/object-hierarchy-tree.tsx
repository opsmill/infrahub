import { Tree, TreeItem, TreeItemContent, TreeItemLoader } from "@infrahub/ui";
import { ListTreeIcon } from "lucide-react";
import React from "react";
import { Collection } from "react-aria-components";
import { Link } from "react-router";

import { Col, Row } from "@/shared/components/container";
import { Icon } from "@/shared/components/display/icon";
import ErrorScreen from "@/shared/components/errors/error-screen";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";
import { classNames } from "@/shared/utils/common";

import { useGetTreeNodesByParent } from "@/entities/nodes/hierarchy/ui/queries/get-tree-nodes-by-parent.query";
import type { NodeCore } from "@/entities/nodes/object/domain/model/node";
import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import { useObjectUrls } from "@/entities/nodes/object/ui/routing/object-urls";
import type { ModelSchema } from "@/entities/schema/domain/model/schema";
import { getSchemaIcon } from "@/entities/schema/domain/rules/get-schema-icon";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

export interface ObjectHierarchyTreeProps {
  treeSchema: ModelSchema;
  currentNodeId?: string;
  defaultExpandedIds?: Array<string>;
}

export function ObjectHierarchyTree({
  treeSchema,
  currentNodeId,
  defaultExpandedIds,
}: ObjectHierarchyTreeProps) {
  const objectUrls = useObjectUrls();

  const { data, isPending, error, hasNextPage, fetchNextPage, isFetchingNextPage } =
    useGetTreeNodesByParent({
      objectKind: treeSchema.kind!,
      parentObjectId: null, // to query for top-level nodes
    });

  if (isPending) {
    return <LoadingIndicator />;
  }

  if (error) {
    return <ErrorScreen message={error.message} />;
  }

  const items = data.pages.flat();

  if (items.length === 0) {
    return (
      <Col className="items-center justify-center py-8">
        <ListTreeIcon className="size-4 text-subtle-muted" />
        <p className="text-lg font-medium">No {treeSchema.label} found</p>
        <p className="text-center text-sm text-subtle-muted">
          Create objects and establish parent-child relationships to build your hierarchy
        </p>
      </Col>
    );
  }

  return (
    <>
      <Link
        to={objectUrls.details(treeSchema.kind!)}
        className="block p-2 text-sm text-subtle hover:underline"
      >
        {treeSchema.label}
      </Link>

      <Tree
        aria-label="Hierarchy tree"
        defaultExpandedKeys={defaultExpandedIds}
        renderEmptyState={() => (
          <Row className="justify-center py-2 text-subtle-muted">No item</Row>
        )}
      >
        <Collection items={items} dependencies={[currentNodeId]}>
          {(node) => (
            <ObjectTreeItem
              node={node}
              hasChildren={node.children.count > 0}
              treeObjectKind={treeSchema.kind!}
              currentNodeId={currentNodeId}
            />
          )}
        </Collection>

        {hasNextPage && (
          <TreeItemLoader isLoading={isFetchingNextPage} onLoadMore={fetchNextPage} />
        )}
      </Tree>
    </>
  );
}

export interface ObjectTreeItemProps {
  node: NodeCore;
  hasChildren: boolean;
  treeObjectKind: string;
  currentNodeId?: string;
  defaultExpanded?: boolean;
}

export function ObjectTreeItem({
  node,
  hasChildren,
  treeObjectKind,
  currentNodeId,
  defaultExpanded = false,
}: ObjectTreeItemProps) {
  const objectUrls = useObjectUrls();

  const [isExpanded, setExpanded] = React.useState(defaultExpanded);
  const { data, fetchNextPage, isFetchingNextPage, isPending, hasNextPage } =
    useGetTreeNodesByParent(
      {
        objectKind: treeObjectKind,
        parentObjectId: node.id,
      },
      { enabled: isExpanded && hasChildren }
    );

  const { schema: nodeSchema } = useSchema(node.__typename);
  const nodeLabel = getNodeLabel(node);
  const childrenNodes = data?.pages.flat() ?? [];

  return (
    <TreeItem
      id={node.id}
      textValue={nodeLabel}
      href={objectUrls.details(node.__typename, node.id)}
      className={classNames(
        currentNodeId === node.id &&
          "bg-selected text-selected-foreground shadow-selected hover:bg-selected-highlight"
      )}
    >
      <TreeItemContent onExpandedChange={() => setExpanded((expanded) => !expanded)}>
        <Icon icon={getSchemaIcon(nodeSchema)} className="mr-2" />
        <span className="truncate">{nodeLabel}</span>
      </TreeItemContent>

      {hasChildren && (
        <>
          <Collection items={childrenNodes} dependencies={[currentNodeId]}>
            {(childNode) => (
              <ObjectTreeItem
                node={childNode}
                hasChildren={childNode.children.count > 0}
                treeObjectKind={treeObjectKind}
                currentNodeId={currentNodeId}
              />
            )}
          </Collection>

          {(isPending || hasNextPage) && (
            <TreeItemLoader
              isLoading={isPending || isFetchingNextPage}
              onLoadMore={fetchNextPage}
            />
          )}
        </>
      )}
    </TreeItem>
  );
}
