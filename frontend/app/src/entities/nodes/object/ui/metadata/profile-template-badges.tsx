import { FileBoxIcon } from "lucide-react";

import { Icon } from "@/shared/components/display/icon";
import { Badge } from "@/shared/components/ui/badge";
import { Link } from "@/shared/components/ui/link";

import type { NodeCore } from "@/entities/nodes/object/domain/model/node";
import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import { useObjectUrls } from "@/entities/nodes/object/ui/routing/object-urls";

interface BadgeProps {
  node: NodeCore;
}

export function ProfileBadge({ node }: BadgeProps) {
  const objectUrls = useObjectUrls();

  const label = getNodeLabel(node);

  return (
    <Link
      to={objectUrls.details(node.__typename, node.id)}
      title={label}
      className="max-w-full min-w-0"
    >
      <Badge variant="green" className="max-w-full font-normal hover:underline">
        <Icon icon="mdi:shape-plus-outline" className="mr-1 shrink-0" />
        <span className="min-w-0 truncate">{label}</span>
      </Badge>
    </Link>
  );
}

export function TemplateBadge({ node }: BadgeProps) {
  const objectUrls = useObjectUrls();

  const label = getNodeLabel(node);

  return (
    <Link
      to={objectUrls.details(node.__typename, node.id)}
      title={label}
      className="max-w-full min-w-0"
    >
      <Badge variant="blue" className="max-w-full font-normal hover:underline">
        <FileBoxIcon className="mr-1 size-3 shrink-0" />
        <span className="min-w-0 truncate">{label}</span>
      </Badge>
    </Link>
  );
}
