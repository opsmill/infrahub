import {
  Button,
  type ButtonProps,
  Menu,
  MenuItem,
  MenuSection,
  MenuTrigger,
  Popover,
  Sheet,
} from "@infrahub/ui";
import { BookTextIcon, ChevronDownIcon, GroupIcon, PencilLineIcon, Trash2Icon } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router";

import TasksStatusIcon from "@/assets/icons/tasks-status.svg?react";

import { constructPath } from "@/shared/api/rest/fetch";
import { Icon } from "@/shared/components/display/icon";
import { SlideOverTitle } from "@/shared/components/display/slide-over";
import { CopyToClipboardMenuItem } from "@/shared/components/menu/copy-to-clipboard-menu-item";

import { NodeChecksMenuSection } from "@/entities/checks/ui/node-checks-menu-section";
import { NodeGeneratorsMenuSection } from "@/entities/generators/ui/node-generators-menu-section";
import { GroupsManager } from "@/entities/groups/ui/groups-manager";
import type { NodeObject } from "@/entities/nodes/object/domain/model/node";
import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import { isNodeRelationshipOne } from "@/entities/nodes/object/domain/rules/is-node-relationship-one";
import ModalDeleteObject from "@/entities/nodes/object/ui/modal-delete-object";
import { ObjectEditSheet } from "@/entities/nodes/object/ui/object-edit/object-edit-sheet";
import {
  getDocumentationUrl,
  getObjectDetailsUrl,
  getObjectGraphqlSandboxUrl,
  getObjectTasksUrl,
} from "@/entities/nodes/object/ui/routing/object-urls";
import type { Permission } from "@/entities/permission/domain/model/permission";
import { getFieldDecision } from "@/entities/permission/domain/rules/get-field-decision";
import { getNodeDecision } from "@/entities/permission/domain/rules/get-node-decision";
import {
  GENERIC_REPOSITORY_KIND,
  REPOSITORY_KIND,
} from "@/entities/repository/domain/model/repository";
import { AbandonRepositoryPushModal } from "@/entities/repository/ui/abandon-repository-push-modal";
import { CheckConnectivityModal } from "@/entities/repository/ui/check-connectivity-modal";
import { RepositoryMenuSection } from "@/entities/repository/ui/repository-menu-section";
import type { ModelSchema } from "@/entities/schema/domain/model/schema";
import { isOfKind } from "@/entities/schema/domain/rules/is-of-kind";

export interface ObjectDetailsMenuProps extends ButtonProps {
  objectSchema: ModelSchema;
  objectData: NodeObject;
  permission: Permission;
}

export function ObjectDetailsMenu({
  objectSchema,
  objectData,
  permission,
  ...props
}: ObjectDetailsMenuProps) {
  const [isManageGroupsDrawerOpen, setIsManageGroupsDrawerOpen] = useState(false);
  const [isEditModalOpen, setIsEditModalOpen] = useState(false);
  const [isDeleteModalOpen, setIsDeleteModalOpen] = useState(false);
  const [isCheckConnectivityOpen, setIsCheckConnectivityOpen] = useState(false);
  const [isAbandonPushOpen, setIsAbandonPushOpen] = useState(false);
  const navigate = useNavigate();

  const nodeLabel = getNodeLabel(objectData);

  const updateDecision = getNodeDecision({ permission, action: "update" });
  const deleteDecision = getNodeDecision({ permission, action: "delete" });
  const groupsDecision = getFieldDecision({ permission, fieldName: "member_of_groups" });

  const isRepository = isOfKind(GENERIC_REPOSITORY_KIND, objectSchema);

  return (
    <>
      <MenuTrigger>
        <Button variant="outline" size="sm" data-testid="object-details-menu" {...props}>
          Actions <ChevronDownIcon className="size-3.5" />
        </Button>

        <Popover placement="bottom end">
          <Menu>
            <MenuSection title="Actions">
              <CopyToClipboardMenuItem textToCopy={objectData.id}>Copy ID</CopyToClipboardMenuItem>
              {objectData.hfid && (
                <CopyToClipboardMenuItem textToCopy={objectData.hfid.toString()}>
                  Copy HFID
                </CopyToClipboardMenuItem>
              )}
            </MenuSection>

            <MenuSection title="Go to">
              <MenuItem href={getObjectTasksUrl(objectData.id)}>
                <TasksStatusIcon width="12" height="12" className="ml-0.5" />
                Tasks
              </MenuItem>
              <MenuItem
                href={constructPath("/path-traversal", [{ name: "source", value: objectData.id }])}
              >
                <Icon icon="mdi:map-marker-path" />
                Find paths
              </MenuItem>
              <MenuItem
                href={constructPath("/schema", [{ name: "kind", value: objectSchema.kind }])}
              >
                <Icon icon="mdi:code-json" />
                View schema
              </MenuItem>
              <MenuItem href={getObjectGraphqlSandboxUrl(objectData.__typename, objectData.id)}>
                <Icon icon="mdi:graphql" />
                GraphQL sandbox
              </MenuItem>
              {objectSchema.documentation && (
                <MenuItem
                  href={getDocumentationUrl(objectSchema.documentation)}
                  target="_blank"
                  rel="noreferrer"
                >
                  <BookTextIcon />
                  Documentation
                </MenuItem>
              )}
            </MenuSection>

            {isRepository && (
              <RepositoryMenuSection
                repositoryId={objectData.id}
                objectSchema={objectSchema}
                onCheckConnectivity={() => setIsCheckConnectivityOpen(true)}
                onAbandonPush={() => setIsAbandonPushOpen(true)}
                permission={permission}
              />
            )}

            <NodeGeneratorsMenuSection node={objectData} />
            <NodeChecksMenuSection node={objectData} />

            <MenuSection title="Manage">
              <MenuItem
                isDisabled={!updateDecision.isAllowed}
                tooltip={updateDecision.message}
                onAction={() => setIsEditModalOpen(true)}
              >
                <PencilLineIcon />
                <span>Edit</span>
              </MenuItem>

              <MenuItem
                isDisabled={!groupsDecision.isAllowed}
                tooltip={groupsDecision.message}
                onAction={() => setIsManageGroupsDrawerOpen(true)}
              >
                <GroupIcon />
                <span>Groups</span>
              </MenuItem>

              <MenuItem
                isDisabled={!deleteDecision.isAllowed}
                tooltip={deleteDecision.message}
                href={constructPath(`/objects/${objectData.__typename}/${objectData.id}/convert`)}
              >
                <Icon icon="mdi:swap-horizontal" className="size-3" />
                Convert object type
              </MenuItem>

              <MenuItem
                isDisabled={!deleteDecision.isAllowed}
                tooltip={deleteDecision.message}
                className="text-danger"
                onAction={() => setIsDeleteModalOpen(true)}
              >
                <Trash2Icon />
                <span>Delete</span>
              </MenuItem>
            </MenuSection>
          </Menu>
        </Popover>
      </MenuTrigger>

      <Sheet isOpen={isManageGroupsDrawerOpen} onOpenChange={setIsManageGroupsDrawerOpen}>
        <SlideOverTitle
          schema={objectSchema}
          currentObjectLabel={nodeLabel}
          title="Manage groups"
          subtitle="Add and unassign groups"
        />
        <GroupsManager schema={objectSchema} objectId={objectData.id} />
      </Sheet>

      <ObjectEditSheet
        isOpen={isEditModalOpen}
        onOpenChange={setIsEditModalOpen}
        schema={objectSchema}
        objectId={objectData.id}
        objectLabel={nodeLabel}
        subtitle={objectSchema.description}
      />

      <ModalDeleteObject
        label={objectSchema.label}
        rowToDelete={objectData}
        isOpen={isDeleteModalOpen}
        onOpenChange={setIsDeleteModalOpen}
        onDelete={() => {
          if (isNodeRelationshipOne(objectData.parent) && objectData.parent.node) {
            navigate(
              getObjectDetailsUrl(objectData.parent.node.__typename, objectData.parent.node.id)
            );
          } else {
            navigate(getObjectDetailsUrl(objectSchema.kind as string));
          }
        }}
      />

      {isRepository && isCheckConnectivityOpen && (
        <CheckConnectivityModal
          repositoryId={objectData.id}
          isOpen
          onOpenChange={() => setIsCheckConnectivityOpen(false)}
        />
      )}

      {isOfKind(REPOSITORY_KIND, objectSchema) && (
        <AbandonRepositoryPushModal
          repositoryId={objectData.id}
          isOpen={isAbandonPushOpen}
          onOpenChange={setIsAbandonPushOpen}
        />
      )}
    </>
  );
}
