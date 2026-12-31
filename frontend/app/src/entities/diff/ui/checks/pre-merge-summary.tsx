import { SchemaChangeImpactStatus } from "@/shared/api/graphql/generated/types";
import { Link } from "@/shared/components/ui/link";

import { usePreMergeRun } from "@/entities/diff/ui/queries/pre-merge-run";
import { useProposedChangeUrls } from "@/entities/proposed-changes/ui/routing/proposed-change-urls";
import { getMergeCheckState } from "@/entities/schema-changes/domain/rules/before-merge-result";
import {
  getCalculationWarning,
  isImpactPending,
} from "@/entities/schema-changes/domain/rules/impact-calculation";
import { MergeCheckTime } from "@/entities/schema-changes/ui/calculation-time";
import { getMergeBlockers } from "@/entities/schema-changes/ui/merge-blockers";
import { MergeVerdict } from "@/entities/schema-changes/ui/merge-overview";
import { useGetBeforeMergeResult } from "@/entities/schema-changes/ui/queries/get-before-merge-result.query";
import {
  getMergeCheckNotice,
  getMergeCheckTitle,
  MERGE_CHECK_LOOK,
} from "@/entities/schema-changes/ui/result-on-main.view";
import { WARNING_LOOK } from "@/entities/schema-changes/ui/schema-change.view";

import type { StateTone } from "./checks-text";

const STATES = {
  NOT_CHECKED: ["none", "Not checked"],
  CHECKING: ["running", "Running"],
  CHECK_FAILED: ["failed", "Could not finish"],
  REFUSED: ["failed", "Blocked"],
  WOULD_FAIL: ["failed", "Would fail"],
  PARTLY_READ: ["none", "Incomplete"],
  PASSES: ["passed", "Passes"],
  UNAVAILABLE: ["none", "Unavailable"],
  STALE: ["none", "Out of date"],
  DATA_CHANGED: ["none", "Data changed"],
  PRIVATE: ["none", "Sign in"],
} as const satisfies Record<string, readonly [StateTone, string]>;

export type SchemaCheck = NonNullable<ReturnType<typeof useSchemaCheck>>;

interface SchemaCheckProps {
  isAuthenticated: boolean;
  enabled: boolean;
  proposedChangeId: string;
  sourceBranch: string;
  destinationBranch: string;
}

export function useSchemaCheck({
  isAuthenticated,
  enabled,
  proposedChangeId,
  sourceBranch,
  destinationBranch,
}: SchemaCheckProps) {
  const proposedChangeUrls = useProposedChangeUrls();

  const query = useGetBeforeMergeResult(
    { branchName: sourceBranch },
    { enabled: enabled && isAuthenticated }
  );
  const run = usePreMergeRun(proposedChangeId);
  const result = query.data;
  if (!enabled) return null;
  const details = (
    <Link
      className="text-sm font-medium whitespace-nowrap"
      to={proposedChangeUrls.details(proposedChangeId, "schema-migrations")}
    >
      Schema Migrations
    </Link>
  );

  function verdict() {
    if (!isAuthenticated)
      return {
        ...MERGE_CHECK_LOOK.NOT_CHECKED,
        status: STATES.PRIVATE,
        title: "Sign in to view pre-merge schema checks",
      };
    if (run?.stopped === "ineligible")
      return {
        ...WARNING_LOOK,
        status: STATES.UNAVAILABLE,
        title: "Pre-merge schema checks unavailable",
        reason: "The source branch cannot run pre-merge schema checks in its current state.",
      };
    if (run?.stopped === "conflict")
      return {
        ...WARNING_LOOK,
        status: STATES.UNAVAILABLE,
        title: "Git conflicts blocked pre-merge schema checks",
        reason: "Resolve the repository conflicts and run all checks again.",
      };
    if (run?.stopped === "timeout")
      return {
        ...WARNING_LOOK,
        status: STATES.UNAVAILABLE,
        title: "The pre-merge schema checks did not return a new result",
        reason: "Check the pipeline tasks or run the pre-merge schema checks in Schema Migrations.",
      };
    if (run && !run.wasRunning && !isImpactPending(result?.status))
      return {
        ...MERGE_CHECK_LOOK.CHECKING,
        status: STATES.CHECKING,
        title: "Waiting for pre-merge schema checks…",
        isBusy: true,
      };
    if (query.error || query.nextStepsError || query.nextDataValidationsError)
      return {
        ...WARNING_LOOK,
        status: STATES.UNAVAILABLE,
        title: "Could not load pre-merge schema checks",
        reason: "Open Schema Migrations to retry.",
      };
    if (result === undefined)
      return {
        ...MERGE_CHECK_LOOK.CHECKING,
        status: STATES.CHECKING,
        title: "Loading pre-merge schema checks…",
        isBusy: true,
      };
    const warning = getCalculationWarning(result);
    if (warning === "UNKNOWN")
      return {
        ...WARNING_LOOK,
        status: STATES.UNAVAILABLE,
        title: "Pre-merge schema checks need refreshing",
        reason: getMergeCheckNotice(result),
      };
    if (warning)
      return {
        ...WARNING_LOOK,
        status: warning === "DATA_CHANGED" ? STATES.DATA_CHANGED : STATES.STALE,
        title:
          warning === "DATA_CHANGED"
            ? "Data changed since the last pre-merge schema checks"
            : "Pre-merge schema checks are out of date",
        reason: "Select Check again in Schema Migrations to refresh the results.",
      };
    const state = getMergeCheckState(result);
    const blockers = getMergeBlockers(result, sourceBranch);
    if (state === "PARTLY_READ" && (query.isLoadingSteps || query.isLoadingValidations))
      return {
        ...MERGE_CHECK_LOOK.CHECKING,
        status: STATES.CHECKING,
        title: "Reading the remaining pre-merge schema check results…",
        isBusy: true,
      };
    return {
      ...MERGE_CHECK_LOOK[state],
      status:
        result?.status === SchemaChangeImpactStatus.WAITING
          ? (["running", "Waiting"] as const)
          : STATES[state],
      title: getMergeCheckTitle(state, result, destinationBranch),
      isBusy: state === "CHECKING",
      reason:
        result?.stage ||
        result?.error ||
        (blockers.length > 0 && blockers.map(({ key, text }) => <div key={key}>{text}</div>)) ||
        result?.steps.items.find((step) => step.error)?.error,
    };
  }

  const view = { isBusy: false, reason: null, ...verdict() };
  const [tone, label] = view.status;
  return {
    id: "schema-integrity",
    tone,
    label,
    look: { tone: view.tone, icon: view.icon },
    loading: isAuthenticated && result === undefined && !query.error,
    details: (
      <section
        aria-label="Pre-merge schema checks"
        className="min-w-0 flex-1 rounded-md bg-content p-4"
      >
        <h2 className="mb-2 text-xs font-medium text-foreground-muted">Pre-merge schema checks</h2>
        <MergeVerdict
          {...view}
          aside={
            isAuthenticated && (
              <>
                {!run && !query.error && result?.calculated_at && (
                  <MergeCheckTime result={result} />
                )}
                {details}
              </>
            )
          }
        />
      </section>
    ),
  };
}
