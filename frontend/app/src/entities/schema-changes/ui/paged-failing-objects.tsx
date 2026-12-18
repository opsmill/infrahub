import type { overrideQueryParams } from "@/shared/api/rest/fetch";
import { pluralize } from "@/shared/utils/string";

import type { FailingNodes } from "@/entities/schema-changes/domain/model/schema-change";
import { SCHEMA_CHANGE_FAILING_NODES_LIMIT } from "@/entities/schema-changes/ui/queries/schema-changes.constants";
import { getHiddenFailingObjectsText } from "@/entities/schema-changes/ui/schema-change.view";
import { SchemaChangeLoadFailed } from "@/entities/schema-changes/ui/schema-change-load-failed";
import { SchemaChangePageNav } from "@/entities/schema-changes/ui/schema-change-page-nav";
import { FailingNodeLink } from "@/entities/schema-changes/ui/schema-change-validations";

interface PagedFailingObjectsProps {
  /** The name of the page buttons, which says which validation the objects fail. */
  label: string;
  /** The page that the result returned with the validation. */
  firstPage: FailingNodes;
  /** The page read for a page after the first. */
  laterPage: { data: FailingNodes | undefined; error: Error | null; refetch: () => void };
  page: number;
  onPageChange: (page: number) => void;
  /** The branch to open each object on; without it, the objects are not linked. */
  branchParam?: overrideQueryParams;
}

/** The objects that fail a validation of a merge check, a page at a time. */
export function PagedFailingObjects({
  label,
  firstPage,
  laterPage,
  page,
  onPageChange,
  branchParam,
}: PagedFailingObjectsProps) {
  const isFirstPage = page === 1;
  const failingNodes = isFirstPage ? firstPage : laterPage.data;
  const { count, hidden_count: hiddenCount, total } = firstPage;
  const kept = count + hiddenCount;

  return (
    <div className="flex flex-col gap-1.5">
      {!isFirstPage && laterPage.error ? (
        <SchemaChangeLoadFailed
          message={`Could not load the failing objects: ${laterPage.error.message}`}
          onRetry={laterPage.refetch}
        />
      ) : (
        <ul className="flex flex-col divide-y rounded-md border bg-content">
          {failingNodes?.items.map((node) => (
            <FailingNodeLink key={node.id} node={node} branchParam={branchParam} />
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
          onPageChange={onPageChange}
        />
      )}
      {total > kept && (
        <p className="text-foreground-muted text-xs">
          The check kept {kept} of the {pluralize(total, "object")} that would fail.
        </p>
      )}
      {hiddenCount > 0 && (
        <p className="text-foreground-muted text-xs">{getHiddenFailingObjectsText(hiddenCount)}</p>
      )}
    </div>
  );
}
