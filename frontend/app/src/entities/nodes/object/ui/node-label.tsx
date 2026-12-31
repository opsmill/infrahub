import { Skeleton } from "@/shared/components/loading/skeleton";
import { classNames } from "@/shared/utils/common";

import { NODE_OBJECT } from "@/entities/nodes/object/domain/model/object-kinds";
import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import {
  type NodeLabelBranch,
  useNodeLabel,
} from "@/entities/nodes/object/ui/queries/get-display-label.query";

type NodeLabelProps = {
  id?: string | null;
  kind?: string;
  branch?: NodeLabelBranch;
  atDate?: Date | null;
  fallbackAtDate?: Date | null;
  className?: string;
};

export const NodeLabel = ({
  id,
  kind = NODE_OBJECT,
  branch,
  atDate,
  fallbackAtDate,
  className,
}: NodeLabelProps) => {
  const { isPending, error, data } = useNodeLabel({
    objectId: id,
    kind,
    enabled: !!id,
    branch,
    atDate,
  });

  if (isPending) {
    return <Skeleton className="h-3 w-14" />;
  }

  if (!id) {
    return <div className="italic">No id provided</div>;
  }

  if (!error && !data && fallbackAtDate) {
    // A node deleted since still has its label in the history at a time it existed.
    return (
      <NodeLabel
        id={id}
        kind={kind}
        branch={branch}
        atDate={fallbackAtDate}
        className={className}
      />
    );
  }

  if (error || !data) {
    return <div className={classNames("italic", className)}>{id}</div>;
  }

  return <div className={classNames("contents", className)}>{getNodeLabel(data)}</div>;
};
