import { Icon } from "@/shared/components/display/icon";
import { InlineDisplay } from "@/shared/components/display/inline-display";
import { LinkPill } from "@/shared/components/ui/link-pill";

import type {
  NodeCore,
  NodeRelationship,
  NodeRelationshipMany,
  NodeRelationshipOne,
} from "@/entities/nodes/object/domain/model/node";
import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import { getObjectDetailsUrl } from "@/entities/nodes/object/ui/routing/object-urls";
import type { RelationshipSchema } from "@/entities/schema/domain/model/schema";
import { getSchemaIcon } from "@/entities/schema/domain/rules/get-schema-icon";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

// Peers shown in a capped column before the rest move behind a "+N" count.
const MAX_VISIBLE_PEERS = 2;

// Both pills keep their natural width when they fit; otherwise the second keeps a readable minimum and the first gives up the rest.
const VISIBLE_PEER_CLASSES = ["min-w-0 shrink", "min-w-0 shrink-0 basis-20 grow max-w-fit"];

export interface TableRelationshipCellProps {
  relationshipSchema: RelationshipSchema;
  relationshipData: NodeRelationship;
}

export function TableRelationshipCell({
  relationshipSchema,
  relationshipData,
}: TableRelationshipCellProps) {
  if (relationshipSchema.cardinality === "one") {
    const { node } = relationshipData as NodeRelationshipOne;

    if (!node) return "-";

    return <RelationshipNodeDisplay node={node} />;
  }

  const nodes = (relationshipData as NodeRelationshipMany).edges
    .map(({ node }) => node)
    .filter((node) => !!node);

  if (!nodes.length) return "-";

  const nodesById = new Map(nodes.map((node) => [node.id, node]));
  const visiblePeerIndex = new Map(
    nodes.slice(0, MAX_VISIBLE_PEERS).map((node, index) => [node.id, index])
  );

  return (
    <InlineDisplay
      items={nodes.map((node) => node.id)}
      maxDisplay={MAX_VISIBLE_PEERS}
      render={(id) => {
        const node = typeof id === "string" ? nodesById.get(id) : undefined;
        if (!node) return null;

        const index = visiblePeerIndex.get(node.id);
        const className =
          nodes.length > 1 && index !== undefined ? VISIBLE_PEER_CLASSES[index] : undefined;

        return <RelationshipNodeDisplay key={node.id} node={node} className={className} />;
      }}
    />
  );
}

interface RelationshipNodeDisplayProps {
  node: NodeCore;
  className?: string;
}

export function RelationshipNodeDisplay({
  node,
  className = "min-w-0 shrink",
}: RelationshipNodeDisplayProps) {
  const { schema } = useSchema(node.__typename);

  if (!schema) return `Schema for ${node.__typename} not found`;

  return (
    <LinkPill href={getObjectDetailsUrl(node.__typename, node.id)} className={className}>
      <Icon icon={getSchemaIcon(schema)} className="shrink-0 text-accent" />
      <span className="truncate">{getNodeLabel(node)}</span>
    </LinkPill>
  );
}
