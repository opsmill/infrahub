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
  const firstPeerId = nodes.length > 1 ? nodes[0]?.id : undefined;

  return (
    <InlineDisplay
      items={nodes.map((node) => node.id)}
      maxDisplay={MAX_VISIBLE_PEERS}
      render={(id) => {
        const node = typeof id === "string" ? nodesById.get(id) : undefined;
        if (!node) return null;

        return (
          <RelationshipNodeDisplay
            key={node.id}
            node={node}
            // The first pill keeps its full label up to a cap, which leaves room for the next pill and the count.
            className={node.id === firstPeerId ? "min-w-0 max-w-3/4" : undefined}
          />
        );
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
