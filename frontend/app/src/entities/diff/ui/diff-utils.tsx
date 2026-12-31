import { LinkButton } from "@infrahub/ui";
import type { ReactNode } from "react";
import { useParams } from "react-router";

import { Icon } from "@/shared/components/display/icon";
import { Badge } from "@/shared/components/ui/badge";

import { NODE_PATH_EXCLUDELIST } from "@/entities/nodes/object/domain/model/object-kinds";
import { NodeLabel } from "@/entities/nodes/object/ui/node-label";
import { useProposedChangeUrls } from "@/entities/proposed-changes/ui/routing/proposed-change-urls";

function extractNodeId(path: string) {
  // Expect an ID immediately following "data/"; support optional leading slash
  const match = path?.match(/(?:^|\/)data\/([\w-]+)(?:\/|$)/);
  return match?.[1] ?? null;
}

function extractNodeProperty(path?: string) {
  // Split and drop empty parts to support "/data/..." and "data/..."
  const parts = path?.split("/").filter(Boolean) ?? [];
  // Find "data" segment and drop "data/<id>"
  const dataIdx = parts.indexOf("data");
  const afterId = dataIdx !== -1 ? parts.slice(dataIdx + 2) : parts.slice(2);
  // Exclude specific path segments
  const nodePath = afterId.filter((item) => !NODE_PATH_EXCLUDELIST.includes(item));
  const label = nodePath.reduce((acc, item) => (acc ? `${acc} > ${item}` : item), "");
  return label;
}

export const getThreadLabel = (path?: string) => {
  return extractNodeProperty(path);
};

// Get thread title from the thread or a defined label
export const getThreadTitle = (thread?: any, label?: string) => {
  if (thread?.object_path?.value) {
    // should match the id in "data/185afbed-0447-a991-33a0-c51c1d4e20ef/description" or "data/185afbed-0447-a991-33a0-c51c1d4e20ef"
    const nodeId = extractNodeId(thread.object_path.value);
    const nodeProperty = extractNodeProperty(thread.object_path.value);

    if (!nodeId) {
      return null;
    }

    const objectLabel = (
      <>
        <NodeLabel id={nodeId} />

        {nodeProperty && (
          <>
            <Icon icon={"mdi:chevron-right"} />
            {nodeProperty}
          </>
        )}
      </>
    );

    return (
      <div className="flex items-center gap-2 text-sm">
        <Badge variant={"gray-outline"}>Object</Badge>

        <ThreadObjectLink nodeId={nodeId}>{objectLabel}</ThreadObjectLink>
      </div>
    );
  }

  if (thread?.artifact_id?.value) {
    return (
      <div className="flex items-center gap-2 text-sm">
        <Badge variant={"gray-outline"}>Artifact</Badge>
        <NodeLabel id={thread?.artifact_id.value} />
      </div>
    );
  }

  const string = thread?.label?.value ?? thread?.display_label ?? label;

  if (!string) {
    return "";
  }

  if (string === "Conversation") {
    return (
      <div className="flex">
        <Badge variant={"gray-outline"}>{string}</Badge>
      </div>
    );
  }

  return (
    <div className="flex">
      <Badge variant={"green"}>{string}</Badge>
    </div>
  );
};

interface ThreadObjectLinkProps {
  nodeId: string;
  children: ReactNode;
}

function ThreadObjectLink({ nodeId, children }: ThreadObjectLinkProps) {
  const { proposedChangeId } = useParams();
  const proposedChangeUrls = useProposedChangeUrls();
  if (!proposedChangeId) return <div className="flex items-center gap-2 px-1">{children}</div>;
  return (
    <LinkButton
      href={`${proposedChangeUrls.details(proposedChangeId, "data")}#${nodeId}`}
      className="flex items-center gap-2 px-1"
      variant="ghost"
    >
      {children}
    </LinkButton>
  );
}
