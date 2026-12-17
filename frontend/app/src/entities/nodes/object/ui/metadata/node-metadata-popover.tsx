import { Button, Popover, PopoverTrigger } from "@infrahub/ui";

import { Icon } from "@/shared/components/display/icon";
import ErrorScreen from "@/shared/components/errors/error-screen";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";

import { MetadataDateRow } from "@/entities/nodes/object/ui/metadata/metadata-date-row";
import { MetadataList } from "@/entities/nodes/object/ui/metadata/metadata-list";
import { OwnersRow } from "@/entities/nodes/object/ui/metadata/owners-row";
import { SourcesRow } from "@/entities/nodes/object/ui/metadata/sources-row";
import { useGetNodeMetadata } from "@/entities/nodes/object/ui/queries/get-node-metadata.query";

interface NodeMetadataPopoverProps {
  objectKind: string;
  objectId: string;
}

export function NodeMetadataPopover(props: NodeMetadataPopoverProps) {
  return (
    <PopoverTrigger>
      <Button
        size="xs"
        shape="circle"
        variant="ghost"
        className="text-foreground-muted"
        aria-label="View node metadata"
      >
        <Icon icon="mdi:information-slab-circle-outline" />
      </Button>

      <Popover className="w-80 max-w-dvw overflow-y-auto overscroll-contain">
        <NodeMetadata {...props} />
      </Popover>
    </PopoverTrigger>
  );
}

function NodeMetadata({ objectKind, objectId }: NodeMetadataPopoverProps) {
  const { data, isPending, error } = useGetNodeMetadata({ objectKind, objectId });

  if (isPending) return <LoadingIndicator className="h-36" />;

  if (error) return <ErrorScreen className="p-4" message={error.message} />;

  return (
    <MetadataList>
      <MetadataDateRow label="Created" date={data.created_at} account={data.created_by} />
      <MetadataDateRow label="Updated" date={data.updated_at} account={data.updated_by} />
      {data.ownership && (
        <>
          <OwnersRow ownership={data.ownership} />
          <SourcesRow sources={data.sources} />
        </>
      )}
    </MetadataList>
  );
}
