import { SchemaChangeImpactStatus } from "@/shared/api/graphql/generated/types";
import { DateDisplay } from "@/shared/components/display/date-display";
import { Link } from "@/shared/components/ui/link";

import { usePreMergeRun } from "@/entities/diff/ui/queries/pre-merge-run";
import { getProposedChangeDetailsUrl } from "@/entities/proposed-changes/ui/routing/proposed-change-urls";
import { getMergeCheckState } from "@/entities/schema-changes/domain/rules/before-merge-result";
import { MergeVerdict } from "@/entities/schema-changes/ui/merge-overview";
import { useGetBeforeMergeResult } from "@/entities/schema-changes/ui/queries/get-before-merge-result.query";
import {
  getMergeCheckTitle,
  MERGE_CHECK_LOOK,
  OUT_OF_DATE_LOOK,
} from "@/entities/schema-changes/ui/result-on-main.view";

interface PreMergeSummaryProps {
  proposedChangeId: string;
  sourceBranch: string;
  destinationBranch: string;
}

export function PreMergeSummary({
  proposedChangeId,
  sourceBranch,
  destinationBranch,
}: PreMergeSummaryProps) {
  const query = useGetBeforeMergeResult({ branchName: sourceBranch }, { enabled: true });
  const run = usePreMergeRun(proposedChangeId);
  const result = query.data;
  const details = (
    <Link
      className="whitespace-nowrap font-medium text-sm"
      to={getProposedChangeDetailsUrl(proposedChangeId, "schema-migrations")}
    >
      Schema migrations
    </Link>
  );

  function verdict() {
    if (run?.stopped === "ineligible")
      return {
        ...OUT_OF_DATE_LOOK,
        title: "Pre-merge checks unavailable",
        reason: "The source branch cannot start a check in its current state.",
      };
    if (run?.stopped === "conflict")
      return {
        ...OUT_OF_DATE_LOOK,
        title: "Git conflicts blocked pre-merge checks",
        reason: "Resolve the repository conflicts and run all checks again.",
      };
    if (run?.stopped === "timeout")
      return {
        ...OUT_OF_DATE_LOOK,
        title: "No new pre-merge result confirmed",
        reason: "Check the pipeline tasks or request a check in Schema migrations.",
      };
    if (run && result?.status !== SchemaChangeImpactStatus.RUNNING)
      return { ...MERGE_CHECK_LOOK.CHECKING, title: "Waiting for pre-merge checks…", isBusy: true };
    if (query.error || query.nextStepsError || query.nextDataValidationsError)
      return {
        ...OUT_OF_DATE_LOOK,
        title: "Could not load pre-merge checks",
        reason: "Open Schema migrations to retry.",
      };
    if (result === undefined)
      return { ...MERGE_CHECK_LOOK.CHECKING, title: "Loading pre-merge checks…", isBusy: true };
    if (result?.out_of_date)
      return {
        ...OUT_OF_DATE_LOOK,
        title: "Pre-merge checks are out of date",
        reason: "Run all checks again to refresh the result.",
      };
    const state = getMergeCheckState(result);
    if (state === "PARTLY_READ" && (query.isLoadingSteps || query.isLoadingValidations))
      return {
        ...MERGE_CHECK_LOOK.CHECKING,
        title: "Reading the remaining merge check results…",
        isBusy: true,
      };
    return {
      ...MERGE_CHECK_LOOK[state],
      title: getMergeCheckTitle(state, result, destinationBranch),
      isBusy: state === "CHECKING",
      reason:
        result?.stage ||
        result?.error ||
        result?.refusals.join(" ") ||
        result?.steps.items.find((step) => step.error)?.error,
    };
  }

  const view = { isBusy: false, reason: null, ...verdict() };
  return (
    <section aria-label="Pre-merge checks" className="mx-4 mb-3 rounded-md bg-content px-4 py-3">
      <h2 className="mb-2 font-medium text-foreground-muted text-xs">Pre-merge checks</h2>
      <MergeVerdict
        {...view}
        aside={
          <>
            {!run && !query.error && result?.calculated_at && (
              <DateDisplay
                date={result.calculated_at}
                fullTimestamp
                containerClassName="text-foreground-muted text-xs"
              />
            )}
            {details}
          </>
        }
      />
    </section>
  );
}
