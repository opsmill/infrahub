import { useQueryClient } from "@tanstack/react-query";
import React from "react";

import { pluralize } from "@/shared/utils/string";
import { getOffset } from "@/shared/utils/table-pagination";

import type { BeforeMergeValidation } from "@/entities/schema-changes/domain/model/before-merge-result";
import { SCHEMA_CHANGE_FAILING_NODES_LIMIT } from "@/entities/schema-changes/ui/queries/schema-changes.constants";
import { getHiddenFailingObjectsText } from "@/entities/schema-changes/ui/schema-change.view";
import { SchemaChangeLoadFailed } from "@/entities/schema-changes/ui/schema-change-load-failed";
import { SchemaChangePageNav } from "@/entities/schema-changes/ui/schema-change-page-nav";
import { FailingNodeLink } from "@/entities/schema-changes/ui/schema-change-validations";

import { useGetBeforeMergeFailingNodes } from "./queries/get-before-merge-failing-nodes.query";
import { getBeforeMergePageError } from "./queries/get-before-merge-result.query";
import type { BeforeMergeFailingNodesKeyParams } from "./queries/schema-change.query-keys";

interface PagedFailingObjectsProps
  extends Omit<BeforeMergeFailingNodesKeyParams, "validationPosition" | "offset"> {
  label: string;
  validation: BeforeMergeValidation;
}

/**
 * The objects that fail a validation of a merge check, a page at a time. The check reads each object
 * on the branch first and then on the default branch, and the API does not say which branch holds
 * it, so the objects are not linked.
 */
export function PagedFailingObjects({ label, validation, ...params }: PagedFailingObjectsProps) {
  const client = useQueryClient();
  const [page, setPage] = React.useState(1);
  const isFirstPage = page === 1;
  const firstPage = validation.failing_nodes;
  const laterPage = useGetBeforeMergeFailingNodes(
    {
      ...params,
      validationPosition: validation.position,
      offset: getOffset(page, SCHEMA_CHANGE_FAILING_NODES_LIMIT),
    },
    { enabled: !isFirstPage }
  );
  const pageError = isFirstPage
    ? null
    : getBeforeMergePageError(client, params.branchName, laterPage);
  const failingNodes = isFirstPage ? firstPage : laterPage.data;
  const { count, hidden_count: hiddenCount, total } = firstPage;
  const kept = count + hiddenCount;

  return (
    <div className="flex flex-col gap-1.5">
      {pageError ? (
        <SchemaChangeLoadFailed
          message={`Could not load the failing objects: ${pageError.error.message}`}
          onRetry={pageError.retry}
        />
      ) : (
        <ul className="flex flex-col divide-y rounded-md border bg-content">
          {failingNodes?.items.map((node) => (
            <FailingNodeLink key={node.id} node={node} />
          ))}
        </ul>
      )}
      {count > SCHEMA_CHANGE_FAILING_NODES_LIMIT && (
        <SchemaChangePageNav
          label={label}
          page={page}
          pageSize={SCHEMA_CHANGE_FAILING_NODES_LIMIT}
          count={count}
          unit="object"
          onPageChange={setPage}
        />
      )}
      {total > kept && (
        <p className="text-xs text-foreground-muted">
          The pre-merge schema checks recorded {kept} of the {pluralize(total, "object")} that would
          fail.
        </p>
      )}
      {hiddenCount > 0 && (
        <p className="text-xs text-foreground-muted">{getHiddenFailingObjectsText(hiddenCount)}</p>
      )}
    </div>
  );
}
