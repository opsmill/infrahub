import { Button } from "@infrahub/ui";
import React from "react";

import { Icon } from "@/shared/components/display/icon";
import { RetryNotice } from "@/shared/components/errors/retry-notice";
import { classNames } from "@/shared/utils/common";
import { pluralize } from "@/shared/utils/string";
import { getOffset } from "@/shared/utils/table-pagination";

import type {
  BeforeMergeResult,
  BeforeMergeValidation,
} from "@/entities/schema-changes/domain/model/before-merge-result";
import { getFailedDataValidations } from "@/entities/schema-changes/domain/rules/before-merge-result";
import { Explanation } from "@/entities/schema-changes/ui/explanation";
import { PagedFailingObjects } from "@/entities/schema-changes/ui/paged-failing-objects";
import { useGetBeforeMergeDataFailingNodes } from "@/entities/schema-changes/ui/queries/get-before-merge-data-failing-nodes.query";
import type { BeforeMergeNextPagesError } from "@/entities/schema-changes/ui/queries/get-before-merge-result.query";
import { SCHEMA_CHANGE_FAILING_NODES_LIMIT } from "@/entities/schema-changes/ui/queries/schema-changes.constants";
import {
  getMigrationLabel,
  getStatusLook,
  STATUS_TONE_TEXT,
} from "@/entities/schema-changes/ui/schema-change.view";

function DataFailingObjects({
  branchName,
  resultId,
  validation,
}: {
  branchName: string;
  resultId: string;
  validation: BeforeMergeValidation;
}) {
  const [page, setPage] = React.useState(1);
  const laterPage = useGetBeforeMergeDataFailingNodes(
    {
      branchName,
      resultId,
      validationPosition: validation.position,
      offset: getOffset(page, SCHEMA_CHANGE_FAILING_NODES_LIMIT),
    },
    { enabled: page > 1 }
  );

  return (
    <PagedFailingObjects
      label={`Pages of the objects that fail ${validation.path}`}
      firstPage={validation.failing_nodes}
      laterPage={laterPage}
      page={page}
      onPageChange={setPage}
    />
  );
}

interface DataValidationsOnMainProps {
  result: BeforeMergeResult;
  branchName: string;
  mainBranchName: string;
  /** "this branch", or "the branch" where the view belongs to a proposed change. */
  here: string;
  /** Why the later pages of data validations could not be read; null once every page is read. */
  nextPagesError: BeforeMergeNextPagesError | null;
}

/**
 * The validations of the constraints that the data changes of the branch raise, which belong to no
 * schema change: a count when they all pass, and each one that did not pass with its objects.
 */
export function DataValidationsOnMain({
  result,
  branchName,
  mainBranchName,
  here,
  nextPagesError,
}: DataValidationsOnMainProps) {
  const [isOpen, setIsOpen] = React.useState(false);
  const detailsId = React.useId();
  const { count } = result.data_validations;
  if (count === 0) return null;

  const failed = getFailedDataValidations(result);
  const read = result.data_validations.items.length;
  const { icon, tone } = getStatusLook(failed.length > 0 ? "FAILED" : "PASSED");

  return (
    <div className="flex flex-col gap-2 border-t pt-2">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-sm">
        <span
          className={classNames(
            "inline-flex min-w-0 grow basis-72 items-start gap-1.5",
            STATUS_TONE_TEXT[tone]
          )}
        >
          <Icon icon={icon} aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
          <span>
            {failed.length > 0
              ? `${read < count ? "At least " : ""}${failed.length} of ${pluralize(count, "data validation")} would fail on ${mainBranchName}`
              : read < count
                ? `The ${read} data validations read of ${count} pass on ${mainBranchName}`
                : `${pluralize(count, "data validation")} ${count === 1 ? "passes" : "pass"} on ${mainBranchName}`}{" "}
            <Explanation label="About data validations">
              Constraints that the data changes of {here} raise.
            </Explanation>
          </span>
        </span>
        {failed.length > 0 && (
          <Button
            variant="ghost"
            size="xs"
            className="ml-auto"
            aria-expanded={isOpen}
            aria-controls={detailsId}
            onPress={() => setIsOpen(!isOpen)}
          >
            <Icon icon={isOpen ? "mdi:chevron-up" : "mdi:chevron-down"} aria-hidden="true" />
            {isOpen ? "Hide details" : "Details"}
          </Button>
        )}
      </div>
      {nextPagesError && (
        <RetryNotice
          message={`Could not load every data validation of the check: ${nextPagesError.error.message}`}
          isRetrying={nextPagesError.isRetrying}
          onRetry={nextPagesError.retry}
          label="Try again"
          className="border-t-0 px-0"
        />
      )}
      {isOpen && (
        <ul id={detailsId} className="flex flex-col gap-3 pb-1 pl-5">
          {failed.map((validation) => (
            <li key={validation.id} className="flex flex-col gap-1.5">
              <p className="flex flex-wrap items-baseline gap-x-2 text-sm">
                <span className="wrap-anywhere font-mono text-xs">{validation.path}</span>
                <span className="text-foreground-muted">
                  {getMigrationLabel(validation.constraint_name)}
                </span>
                {validation.failing_nodes.total > 0 && (
                  <span className="text-danger tabular-nums">
                    {pluralize(validation.failing_nodes.total, "object")} would fail
                  </span>
                )}
              </p>
              {validation.error && <p className="text-danger text-sm">{validation.error}</p>}
              {validation.failing_nodes.total > 0 && (
                <DataFailingObjects
                  branchName={branchName}
                  resultId={result.id}
                  validation={validation}
                />
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
