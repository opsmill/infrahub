import { Id } from "@/shared/components/ui/id";
import { Link } from "@/shared/components/ui/link";

import type { useSourceObjectUrls } from "@/entities/nodes/object/ui/routing/object-urls";

interface TaskRelatedNodeLinkProps {
  id: string;
  kind: string;
  updatedAt: string;
  urls: ReturnType<typeof useSourceObjectUrls>;
}

export function TaskRelatedNodeLink({ id, kind, updatedAt, urls }: TaskRelatedNodeLinkProps) {
  return (
    <Link to={urls.details(kind, id)}>
      <Id id={id} kind={kind} branch={urls.labelBranch} date={new Date(updatedAt)} preventCopy />
    </Link>
  );
}
