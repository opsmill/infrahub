import { Button, Menu, MenuItem, MenuTrigger, Popover } from "@infrahub/ui";
import { type ColumnDef, createColumnHelper } from "@tanstack/react-table";
import { EllipsisVerticalIcon, PencilLineIcon } from "lucide-react";
import React from "react";

import { Col, Row } from "@/shared/components/container";
import { Icon } from "@/shared/components/display/icon";
import ErrorScreen from "@/shared/components/errors/error-screen";
import { DataTable } from "@/shared/components/table/data-table";
import { InfiniteScroll } from "@/shared/components/utils/infinite-scroll";

import { RELATIONSHIP_COLUMN_SURFACE } from "@/entities/nodes/columns/domain/rules/column-surfaces";
import { ColumnsPicker } from "@/entities/nodes/columns/ui/columns-picker";
import { useColumnVisibility } from "@/entities/nodes/columns/ui/hooks/use-column-visibility";
import { useFilters } from "@/entities/nodes/filters/ui/hooks/use-filters";
import type { NodeObject } from "@/entities/nodes/object/domain/model/node";
import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import { ObjectEditSheet } from "@/entities/nodes/object/ui/object-edit/object-edit-sheet";
import { ActionsHeaderCell } from "@/entities/nodes/object/ui/object-table/cells/actions-header-cell";
import { StickyRightCell } from "@/entities/nodes/object/ui/object-table/cells/style";
import { ObjectTableEmpty } from "@/entities/nodes/object/ui/object-table/object-table-empty";
import { getObjectTableColumns } from "@/entities/nodes/object/ui/object-table/utils/get-object-table-columns";
import { canDissociateRelationship } from "@/entities/nodes/relationships/domain/rules/can-dissociate-relationship";
import { DissociateRelationshipsModal } from "@/entities/nodes/relationships/ui/dissociate-relationships-modal";
import { useObjectRelationships } from "@/entities/nodes/relationships/ui/queries/get-object-relationships.query";
import { useGetRelationshipCount } from "@/entities/nodes/relationships/ui/queries/get-relationship-count.query";
import { ToolbarDissociateAction } from "@/entities/nodes/relationships/ui/relationship-table/toolbar-dissociate-action";
import type { Permission } from "@/entities/permission/domain/model/permission";
import { PERMISSION_DENY_ALL } from "@/entities/permission/domain/model/permission";
import { useGetObjectPermissions } from "@/entities/permission/ui/queries/get-object-permissions.query";
import type { ModelSchema } from "@/entities/schema/domain/model/schema";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

import {
  LinkMetadataContent,
  RelationshipInfoButton,
  RelationshipMetadataButton,
  type RelationshipRef,
  RelationshipTitle,
  useScenario,
} from "./metadata";

export interface TabVariant {
  name: string;
  /** What opens the relationship metadata popover, and where it sits. */
  relationship: "info-button" | "labeled-button" | "tab-button" | "toolbar-title";
}

const columnHelper = createColumnHelper<NodeObject>();

interface ActionsCellProps {
  index: number;
  parentId: string;
  parentKind: string;
  permission: Permission;
  peer: NodeObject;
  relationshipName: string;
  relationshipsCount: number;
}

/** Today's row actions, with the link metadata in the place each direction gives it. */
function ActionsCell({
  index,
  parentId,
  parentKind,
  permission,
  peer,
  relationshipName,
  relationshipsCount,
}: ActionsCellProps) {
  const [showMetadata, setShowMetadata] = React.useState(false);
  const actionsRef = React.useRef<HTMLButtonElement>(null);
  const [showEditForm, setShowEditForm] = React.useState(false);
  const [showDissociateModal, setShowDissociateModal] = React.useState(false);
  const { schema: parentSchema } = useSchema(parentKind);
  const link = useScenario().link(index);
  const peerLabel = getNodeLabel(peer);

  if (!parentSchema) return <ErrorScreen message={`Schema not found for ${parentKind}`} />;

  const { isAllowed: isEditAllowed, message: editTooltipMessage } = permission.update;
  const isDissociateAllowed = canDissociateRelationship({
    parentSchema,
    relationshipName,
    relationshipsCount,
  });

  return (
    <>
      <StickyRightCell>
        <MenuTrigger>
          <Button
            ref={actionsRef}
            size="sm"
            shape="square"
            variant="ghost"
            aria-label={`${peerLabel} actions`}
          >
            <EllipsisVerticalIcon className="text-foreground-muted" />
          </Button>

          <Popover placement="bottom end">
            <Menu aria-label="Relationship actions">
              <MenuItem onAction={() => setShowMetadata(true)}>
                <Icon icon="mdi:information-slab-circle-outline" className="text-base" />
                View metadata
              </MenuItem>
              <MenuItem
                isDisabled={!isEditAllowed}
                tooltip={editTooltipMessage}
                onAction={() => setShowEditForm(true)}
              >
                <PencilLineIcon />
                <span>Edit</span>
              </MenuItem>
              {isDissociateAllowed && (
                <MenuItem
                  isDisabled={!isEditAllowed}
                  tooltip={editTooltipMessage}
                  onAction={() => setShowDissociateModal(true)}
                >
                  <Icon icon="mdi:link-variant-remove" />
                  <span>Dissociate</span>
                </MenuItem>
              )}
            </Menu>
          </Popover>
        </MenuTrigger>
      </StickyRightCell>

      <Popover
        triggerRef={actionsRef}
        isOpen={showMetadata}
        onOpenChange={setShowMetadata}
        placement="bottom end"
        className="max-w-[calc(100vw-2rem)] overflow-y-auto overscroll-contain text-sm"
      >
        <LinkMetadataContent label={peerLabel} peerKind={peer.__typename} link={link} />
      </Popover>

      <ObjectEditSheet
        isOpen={showEditForm}
        onOpenChange={() => setShowEditForm(false)}
        schema={parentSchema}
        objectId={peer.id}
        objectKind={peer.__typename}
        objectLabel={peerLabel}
      />

      {showDissociateModal && (
        <DissociateRelationshipsModal
          objectId={parentId}
          relationshipLabel={peerLabel}
          relationshipIds={[peer.id]}
          relationshipName={relationshipName}
          isOpen={true}
          onOpenChange={setShowDissociateModal}
        />
      )}
    </>
  );
}

function getActionsColumn(
  params: Omit<ActionsCellProps, "index" | "peer" | "permission"> & { permission?: Permission }
): ColumnDef<NodeObject> {
  const { permission = PERMISSION_DENY_ALL, ...rest } = params;
  return columnHelper.display({
    id: "actions",
    header: () => <ActionsHeaderCell />,
    cell: ({ row }) => (
      <ActionsCell index={row.index} peer={row.original} permission={permission} {...rest} />
    ),
  });
}

export interface ProtoRelationshipTableProps {
  variant: TabVariant;
  parentKind: string;
  parentId: string;
  relationshipName: string;
  relationship: RelationshipRef;
  relationshipSchema: ModelSchema;
  toolbarEndActions?: React.ReactNode;
}

/** Copy of the relationship tab table; only the metadata places change between directions. */
export function ProtoRelationshipTable({
  variant,
  parentKind,
  parentId,
  relationshipName,
  relationship,
  relationshipSchema,
  toolbarEndActions,
}: ProtoRelationshipTableProps) {
  const { schema: parentSchema } = useSchema(parentKind);
  const { data: permission } = useGetObjectPermissions(parentKind);
  const [filters] = useFilters();
  const { columnVisibility } = useColumnVisibility(relationshipSchema, RELATIONSHIP_COLUMN_SURFACE);
  const { data: count } = useGetRelationshipCount({
    objectKind: parentKind,
    objectId: parentId,
    relationshipName,
  });
  const { data, fetchNextPage, error, hasNextPage, isPending, isFetchingNextPage } =
    useObjectRelationships({
      relationshipSchema,
      parentId,
      parentKind,
      relationshipName,
      filters,
    });

  if (error) return <ErrorScreen message={error.message} />;

  const flatData = data?.pages?.flat() ?? [];
  const columns = [
    ...getObjectTableColumns(relationshipSchema, { headerProps: { isDisabled: true } }),
    getActionsColumn({
      parentId,
      parentKind,
      relationshipName,
      permission,
      relationshipsCount: flatData.length,
    }),
  ];

  const isDissociateAllowed =
    parentSchema &&
    canDissociateRelationship({
      parentSchema,
      relationshipName,
      relationshipsCount: flatData.length,
    });

  return (
    <Col className="gap-0">
      <Row className="items-center p-2">
        {variant.relationship === "toolbar-title" && (
          <RelationshipTitle relationship={relationship} />
        )}
        {variant.relationship === "info-button" && (
          <RelationshipInfoButton relationship={relationship} />
        )}
        {variant.relationship === "labeled-button" && (
          <RelationshipMetadataButton relationship={relationship} />
        )}
        <ColumnsPicker schema={relationshipSchema} surface={RELATIONSHIP_COLUMN_SURFACE} />
        {toolbarEndActions && <Row className="ml-auto items-center">{toolbarEndActions}</Row>}
      </Row>

      <InfiniteScroll
        scrollX
        className="bg-table-frame"
        hasNextPage={hasNextPage}
        onLoadMore={fetchNextPage}
      >
        <DataTable
          columns={columns}
          columnVisibility={columnVisibility}
          count={count}
          data={flatData}
          isLoading={isPending || isFetchingNextPage}
          renderEmpty={() => <ObjectTableEmpty schema={relationshipSchema} />}
          toolbarActions={
            isDissociateAllowed
              ? ({ selectedRows }) => (
                  <ToolbarDissociateAction
                    objectId={parentId}
                    parentKind={parentKind}
                    relationshipIds={selectedRows.map((row) => row.id)}
                    relationshipName={relationshipName}
                    relationshipLabel="all selected rows"
                  />
                )
              : undefined
          }
        />
      </InfiniteScroll>
    </Col>
  );
}
