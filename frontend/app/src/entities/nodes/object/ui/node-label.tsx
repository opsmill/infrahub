import { Skeleton } from "@/shared/components/loading/skeleton";
import { classNames } from "@/shared/utils/common";

import { NODE_OBJECT } from "@/entities/nodes/object/domain/model/object-kinds";
import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import { useNodeLabel } from "@/entities/nodes/object/ui/queries/get-display-label.query";

type NodeLabelProps = {
  id?: string | null;
  kind?: string;
  branch?: string | null;
  className?: string;
};

export const NodeLabel = ({ id, kind = NODE_OBJECT, branch, className }: NodeLabelProps) => {
  const { isPending, error, data } = useNodeLabel({ objectId: id, kind, enabled: !!id, branch });

  if (isPending) {
    return <Skeleton className="h-3 w-14" />;
  }

  if (!id) {
    return <div className="italic">No id provided</div>;
  }

  // The data is an empty object when the query returns no node, e.g. for a deleted account.
  const label = error ? null : getNodeLabel(data);

  if (!label) {
    return <div className={classNames("italic", className)}>{id}</div>;
  }

  return <div className={classNames("contents", className)}>{label}</div>;
};
