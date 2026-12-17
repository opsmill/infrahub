import { FileBoxIcon } from "lucide-react";

import { Icon } from "@/shared/components/display/icon";
import { Badge } from "@/shared/components/ui/badge";
import { Link } from "@/shared/components/ui/link";

import type { NodeCore } from "@/entities/nodes/object/domain/model/node";
import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import { getObjectDetailsUrl } from "@/entities/nodes/object/ui/routing/object-urls";

interface BadgeProps {
  node: NodeCore;
}

export function ProfileBadge({ node }: BadgeProps) {
  return (
    <Link to={getObjectDetailsUrl(node.__typename, node.id)}>
      <Badge variant="green" className="font-normal hover:underline">
        <Icon icon="mdi:shape-plus-outline" className="mr-1" /> {getNodeLabel(node)}
      </Badge>
    </Link>
  );
}

export function TemplateBadge({ node }: BadgeProps) {
  return (
    <Link to={getObjectDetailsUrl(node.__typename, node.id)}>
      <Badge variant="blue" className="font-normal hover:underline">
        <FileBoxIcon className="mr-1 size-3" /> {getNodeLabel(node)}
      </Badge>
    </Link>
  );
}
