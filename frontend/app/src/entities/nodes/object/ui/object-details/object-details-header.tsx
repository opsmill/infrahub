import { useParams } from "react-router";

import { CopyToClipboardButton } from "@/shared/components/buttons/copy-to-clipboard-button";
import { RefreshButton } from "@/shared/components/buttons/refresh-button";
import { HeaderContainer } from "@/shared/components/layout/header-container";
import { Skeleton } from "@/shared/components/loading/skeleton";

import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import { NodeMetadataPopover } from "@/entities/nodes/object/ui/metadata/node-metadata-popover";
import { DetailsButtons } from "@/entities/nodes/object/ui/object-details/action-buttons/details-buttons";
import { ObjectDetailsMenu } from "@/entities/nodes/object/ui/object-details/object-details-menu";
import { useGetObject } from "@/entities/nodes/object/ui/queries/get-object.query";
import { objectQueryKeys } from "@/entities/nodes/object/ui/queries/object.query-keys";
import type { Permission } from "@/entities/permission/domain/model/permission";
import type { ModelSchema } from "@/entities/schema/domain/model/schema";
import { getTaskDetailsRefreshKeys } from "@/entities/tasks/ui/queries/tasks.query-keys";

interface ObjectDetailsHeaderProps {
  objectSchema: ModelSchema;
  objectId: string;
  permission: Permission;
}

export function ObjectDetailsHeader({
  objectSchema,
  objectId,
  permission,
}: ObjectDetailsHeaderProps) {
  const { taskId } = useParams();
  const { data: objectData, isPending, error } = useGetObject({ objectSchema, objectId });

  if (isPending) {
    return (
      <HeaderContainer>
        <Skeleton className="h-8 w-60" />
        <Skeleton className="ml-auto h-8 w-25" />
      </HeaderContainer>
    );
  }

  if (error) return null;

  return (
    <HeaderContainer>
      <h1 className="truncate font-bold text-xl">{getNodeLabel(objectData)}</h1>
      <CopyToClipboardButton data={getNodeLabel(objectData)} />
      <NodeMetadataPopover objectId={objectId} objectKind={objectSchema.kind!} />

      <RefreshButton
        className="ml-auto"
        queryKeys={[objectQueryKeys.all, ...getTaskDetailsRefreshKeys(taskId)]}
      />

      <DetailsButtons
        schema={objectSchema}
        objectDetailsData={objectData}
        permission={permission}
      />

      <ObjectDetailsMenu
        objectSchema={objectSchema}
        objectData={objectData}
        permission={permission}
      />
    </HeaderContainer>
  );
}
