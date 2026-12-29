import { Button } from "@infrahub/ui";
import React from "react";

import { Icon } from "@/shared/components/display/icon";
import { RetryNotice } from "@/shared/components/errors/retry-notice";
import { classNames } from "@/shared/utils/common";
import { pluralize } from "@/shared/utils/string";

import type { BeforeMergeResult } from "@/entities/schema-changes/domain/model/before-merge-result";
import { getFailedDataValidations } from "@/entities/schema-changes/domain/rules/before-merge-result";
import { getCalculationWarning } from "@/entities/schema-changes/domain/rules/impact-calculation";
import { Explanation } from "@/entities/schema-changes/ui/explanation";
import { PagedFailingObjects } from "@/entities/schema-changes/ui/paged-failing-objects";
import type { BeforeMergeNextPagesError } from "@/entities/schema-changes/ui/queries/get-before-merge-result.query";
import {
  getMigrationLabel,
  getStatusLook,
  STATUS_TONE_TEXT,
  type StatusLook,
  WARNING_LOOK,
} from "@/entities/schema-changes/ui/schema-change.view";

interface DataValidationsOnMainProps {
  result: BeforeMergeResult;
  branchName: string;
  mainBranchName: string;
  /** "this branch", or "the branch" where the view belongs to a proposed change. */
  here: string;
  /** Why the later pages of data validations could not be read; null once every page is read. */
  nextPagesError: BeforeMergeNextPagesError | null;
}

function getValidationSummary(
  result: BeforeMergeResult,
  main: string,
  failures: number
): StatusLook & { text: string } {
  const { count, items } = result.data_validations;
  const partial = items.length < count;
  const historical = !!getCalculationWarning(result);
  const total = pluralize(count, "data validation");
  if (failures) {
    const outcome = historical ? "would have failed at the last check" : `would fail on ${main}`;
    return {
      ...getStatusLook("FAILED"),
      text: `${partial ? "At least " : ""}${failures} of ${total} ${outcome}`,
    };
  }
  if (partial) {
    return {
      ...WARNING_LOOK,
      text: `${items.length} of ${total} loaded. No failures found so far.`,
    };
  }
  if (historical) {
    return {
      ...getStatusLook("PASSED"),
      tone: "muted",
      text: `${total} would have passed at the last check`,
    };
  }
  return {
    ...getStatusLook("PASSED"),
    text: `${total} ${count === 1 ? "passes" : "pass"} on ${main}`,
  };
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
  const { icon, tone, text } = getValidationSummary(result, mainBranchName, failed.length);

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
            {text}{" "}
            <Explanation label="About data validations">
              These validations check whether data changes on {here} would meet the constraints on{" "}
              {mainBranchName}. For example, two objects could have the same value for a unique
              field after the merge.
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
          message={`Could not load all data validations: ${nextPagesError.error.message}`}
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
                <span className="font-mono text-xs wrap-anywhere">{validation.path}</span>
                <span className="text-foreground-muted">
                  {getMigrationLabel(validation.constraint_name)}
                </span>
                {validation.failing_nodes.total > 0 && (
                  <span className="text-danger tabular-nums">
                    {pluralize(validation.failing_nodes.total, "object")} would fail
                  </span>
                )}
              </p>
              {validation.error && <p className="text-sm text-danger">{validation.error}</p>}
              {validation.failing_nodes.total > 0 && (
                <PagedFailingObjects
                  source={{ kind: "data" }}
                  label={`Pages of the objects that fail ${validation.path}`}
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
