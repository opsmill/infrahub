import type { overrideQueryParams } from "@/shared/api/rest/fetch";
import { Link } from "@/shared/components/ui/link";
import { QSP } from "@/shared/config/qsp";
import { pluralize } from "@/shared/utils/string";

import { useDefaultBranch } from "@/entities/branches/ui/hooks/use-default-branch";
import { getObjectDetailsUrl } from "@/entities/nodes/object/ui/routing/object-urls";
import type {
  FailingNode,
  FailingNodes,
  Page,
  SchemaChangeValidation,
} from "@/entities/schema-changes/domain/model/schema-change";
import { SchemaChangeStatusBadge } from "@/entities/schema-changes/ui/schema-change-status-badge";

function FailingNodeLink({
  node,
  branchParam,
}: {
  node: FailingNode;
  branchParam: overrideQueryParams;
}) {
  const label = node.display_label ?? node.id;
  return (
    <li className="flex flex-wrap items-baseline gap-x-2 text-sm">
      {node.kind ? (
        <Link to={getObjectDetailsUrl(node.kind, node.id, [branchParam])}>{label}</Link>
      ) : (
        label
      )}
      {node.kind && <span className="font-mono text-foreground-muted text-xs">{node.kind}</span>}
      {node.detail && <span className="text-foreground-muted text-xs">{node.detail}</span>}
    </li>
  );
}

function FailingNodeList({
  failingNodes,
  branchParam,
}: {
  failingNodes: FailingNodes;
  branchParam: overrideQueryParams;
}) {
  const notShown = failingNodes.count - failingNodes.items.length;

  return (
    <div className="flex flex-col gap-1">
      <p className="text-sm">{pluralize(failingNodes.total, "failing node")}</p>
      {failingNodes.items.length > 0 && (
        <ul className="flex flex-col gap-0.5 pl-4">
          {failingNodes.items.map((node) => (
            <FailingNodeLink key={node.id} node={node} branchParam={branchParam} />
          ))}
        </ul>
      )}
      {notShown > 0 && (
        <p className="text-foreground-muted text-xs">
          {pluralize(notShown, "more node")} not shown
        </p>
      )}
      {failingNodes.hidden_count > 0 && (
        <p className="text-foreground-muted text-xs">
          {pluralize(failingNodes.hidden_count, "node")} you cannot view
        </p>
      )}
    </div>
  );
}

interface SchemaChangeValidationsProps {
  title: string;
  validations: Page<SchemaChangeValidation>;
  /** The branch whose data the validations read, which holds their failing nodes. */
  branchName: string;
}

export function SchemaChangeValidations({
  title,
  validations,
  branchName,
}: SchemaChangeValidationsProps) {
  const defaultBranch = useDefaultBranch();
  const notShown = validations.count - validations.items.length;
  const branchParam: overrideQueryParams =
    branchName === defaultBranch?.name
      ? { name: QSP.BRANCH, exclude: true }
      : { name: QSP.BRANCH, value: branchName };

  return (
    <div className="flex flex-col gap-2">
      <h5 className="font-medium text-sm">{title}</h5>
      <ul className="flex flex-col divide-y rounded-md border bg-content">
        {validations.items.map((validation) => (
          <li key={validation.id} className="flex flex-col gap-1.5 px-3 py-2">
            <div className="flex flex-wrap items-center gap-2">
              <SchemaChangeStatusBadge status={validation.result} />
              <span className="font-mono text-xs">{validation.constraint_name}</span>
              <span className="font-mono text-foreground-muted text-xs">{validation.path}</span>
            </div>
            {validation.error && <p className="text-danger text-sm">{validation.error}</p>}
            {validation.failing_nodes.total > 0 && (
              <FailingNodeList failingNodes={validation.failing_nodes} branchParam={branchParam} />
            )}
          </li>
        ))}
      </ul>
      {notShown > 0 && (
        <p className="text-foreground-muted text-xs">
          {pluralize(notShown, "more validation")} not shown
        </p>
      )}
    </div>
  );
}
