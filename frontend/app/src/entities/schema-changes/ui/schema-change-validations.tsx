import type { overrideQueryParams } from "@/shared/api/rest/fetch";
import { CountBadge } from "@/shared/components/display/count-badge";
import { Link } from "@/shared/components/ui/link";
import { pluralize } from "@/shared/utils/string";

import { getObjectDetailsUrl } from "@/entities/nodes/object/ui/routing/object-urls";
import type {
  FailingNode,
  FailingNodes,
  Page,
  SchemaChangeValidation,
} from "@/entities/schema-changes/domain/model/schema-change";
import { useBranchQueryParam } from "@/entities/schema-changes/ui/hooks/use-branch-query-param";
import {
  getHiddenFailingObjectsText,
  getMigrationLabel,
} from "@/entities/schema-changes/ui/schema-change.view";
import { SchemaChangeStatusText } from "@/entities/schema-changes/ui/schema-change-status-text";

/** A failing object, linked on a branch when one is given and the API names its kind. */
export function FailingNodeLink({
  node,
  branchParam,
}: {
  node: FailingNode;
  branchParam?: overrideQueryParams;
}) {
  const label = node.display_label ?? node.id;
  return (
    <li className="flex flex-wrap items-baseline gap-x-2 px-3 py-1.5 text-sm">
      {node.kind && branchParam ? (
        <Link to={getObjectDetailsUrl(node.kind, node.id, [branchParam])}>{label}</Link>
      ) : (
        <span>{label}</span>
      )}
      {node.kind && <span className="font-mono text-foreground-muted text-xs">{node.kind}</span>}
      {node.detail && <span className="text-foreground-muted text-xs">{node.detail}</span>}
    </li>
  );
}

/** The failing objects of a validation, linked on the branch whose data the validation read. */
export function FailingNodeList({
  failingNodes,
  branchParam,
  "aria-label": ariaLabel,
}: {
  failingNodes: FailingNodes;
  branchParam?: overrideQueryParams;
  "aria-label"?: string;
}) {
  const notShown = failingNodes.count - failingNodes.items.length;

  return (
    <div className="flex flex-col gap-1 border-t bg-content-muted py-1.5 sm:pl-6">
      {failingNodes.items.length > 0 && (
        <ul aria-label={ariaLabel} className="flex flex-col">
          {failingNodes.items.map((node) => (
            <FailingNodeLink key={node.id} node={node} branchParam={branchParam} />
          ))}
        </ul>
      )}
      {notShown > 0 && (
        <p className="px-3 text-foreground-muted text-xs">
          {pluralize(notShown, "more object")} not shown
        </p>
      )}
      {failingNodes.hidden_count > 0 && (
        <p className="px-3 text-foreground-muted text-xs">
          {getHiddenFailingObjectsText(failingNodes.hidden_count)}
        </p>
      )}
    </div>
  );
}

interface SchemaChangeValidationsProps {
  title?: string;
  validations: Page<SchemaChangeValidation>;
  /** The branch whose data the validations read, which holds their failing objects. */
  branchName?: string;
}

export function SchemaChangeValidations({
  title,
  validations,
  branchName,
}: SchemaChangeValidationsProps) {
  const notShown = validations.count - validations.items.length;
  const branchParam = useBranchQueryParam(branchName);

  return (
    <div className="flex flex-col gap-2">
      {title && (
        <h4 className="flex items-center gap-2 font-medium text-sm">
          {title}
          <CountBadge count={validations.count} variant="pill" />
        </h4>
      )}
      <ul className="flex flex-col divide-y overflow-hidden rounded-lg border bg-content">
        {validations.items.map((validation) => (
          <li key={validation.id}>
            <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 px-3 py-2 text-sm">
              <span className="min-w-0 grow">
                <span className="wrap-anywhere font-mono text-xs">{validation.path}</span>
                <span className="text-foreground-muted">
                  {" "}
                  · {getMigrationLabel(validation.constraint_name)}
                </span>
              </span>
              {validation.failing_nodes.total > 0 ? (
                <span className="text-danger tabular-nums">
                  {pluralize(validation.failing_nodes.total, "failing object")}
                </span>
              ) : (
                <SchemaChangeStatusText status={validation.result} />
              )}
            </div>
            {validation.error && (
              <p className="px-3 pb-2 text-danger text-sm">{validation.error}</p>
            )}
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
