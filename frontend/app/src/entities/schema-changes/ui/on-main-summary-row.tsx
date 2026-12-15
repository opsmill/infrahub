import {
  SchemaChangeImpactStatus,
  SchemaChangeStepStatus,
} from "@/shared/api/graphql/generated/types";
import { DateDisplay } from "@/shared/components/display/date-display";
import { Icon } from "@/shared/components/display/icon";
import { classNames } from "@/shared/utils/common";

import { useDefaultBranch } from "@/entities/branches/ui/hooks/use-default-branch";
import { useIsBranchMerged } from "@/entities/branches/ui/hooks/use-is-branch-merged";
import type { BeforeMergeResult } from "@/entities/schema-changes/domain/model/before-merge-result";
import type { SchemaChangeDetail } from "@/entities/schema-changes/domain/model/schema-change";
import { getRevisionOnMain } from "@/entities/schema-changes/domain/rules/before-merge-result";
import { formatSchemaChangeVersion } from "@/entities/schema-changes/domain/rules/schema-change-history";
import {
  CheckMergeButton,
  CheckMergeStartError,
} from "@/entities/schema-changes/ui/check-merge-button";
import { useCalculateBeforeMergeResult } from "@/entities/schema-changes/ui/queries/calculate-before-merge-result.mutation";
import { useGetBeforeMergeResult } from "@/entities/schema-changes/ui/queries/get-before-merge-result.query";
import { useIsMergeCheckShown } from "@/entities/schema-changes/ui/result-on-main";
import {
  getRevisionOnMainText,
  OUT_OF_DATE_LOOK,
  REVISION_ON_MAIN_LOOK,
} from "@/entities/schema-changes/ui/result-on-main.view";
import { STATUS_TONE_TEXT } from "@/entities/schema-changes/ui/schema-change.view";
import { SummaryRow } from "@/entities/schema-changes/ui/schema-change-summary-parts";

/** When the check read the branch, and whether the schema changed after it. */
export function CheckTime({
  result,
  branchName,
  mainBranchName,
}: {
  result: BeforeMergeResult;
  branchName: string;
  mainBranchName: string;
}) {
  const isRunning = result.status === SchemaChangeImpactStatus.RUNNING;
  return (
    <>
      <span className="inline-flex flex-wrap items-center gap-x-1 text-foreground-muted text-xs">
        {isRunning ? "Started" : "Checked"}
        <DateDisplay
          date={result.calculated_at}
          fullTimestamp
          containerClassName="inline-flex"
          className="text-xs tabular-nums"
        />
      </span>
      {result.out_of_date && (
        <span
          className={classNames(
            "inline-flex items-start gap-1 text-xs",
            STATUS_TONE_TEXT[OUT_OF_DATE_LOOK.tone]
          )}
        >
          <Icon icon={OUT_OF_DATE_LOOK.icon} aria-hidden="true" className="mt-0.5 shrink-0" />
          Out of date: the schema of {branchName} or {mainBranchName} changed, or {branchName} was
          rebased, after this check.
        </span>
      )}
    </>
  );
}

/** A line of the summary of an applied revision: what the merge into the default branch would do with it. */
export function OnMainSummaryRow({ change }: { change: SchemaChangeDetail }) {
  const defaultBranch = useDefaultBranch();
  // A proposed change checks the whole merge above the history, with its own button.
  const isMergeCheckShown = useIsMergeCheckShown();
  // The merge of a merged branch is done, and the check of it is refused.
  const isMerged = useIsBranchMerged(change.branch);
  const calculate = useCalculateBeforeMergeResult();
  // The default branch merges into no other branch, so it has nothing to check.
  const isMergeable = !!defaultBranch && change.branch !== defaultBranch.name;
  const { data: result } = useGetBeforeMergeResult(
    { branchName: change.branch },
    { enabled: isMergeable }
  );
  if (!isMergeable || result === undefined) return null;

  // Null for a revision that no merge takes, such as a staged one, which has its own impact.
  const onMain = getRevisionOnMain(result, change);
  if (!onMain) return null;

  const mainBranchName = defaultBranch.name;
  const { step } = onMain;
  const { icon, tone } = REVISION_ON_MAIN_LOOK[onMain.state];
  const isRefusedEarlier = step?.status === SchemaChangeStepStatus.NOT_CHECKED;

  return (
    <SummaryRow icon={icon} iconClassName={STATUS_TONE_TEXT[tone]}>
      <div className="flex min-w-0 grow basis-72 flex-col gap-0.5">
        <span className={classNames("font-semibold", STATUS_TONE_TEXT[tone])}>
          {getRevisionOnMainText(onMain, mainBranchName)}
        </span>
        {step?.error && <span className="break-words">{step.error}</span>}
        {isRefusedEarlier && (
          <span className="text-foreground-muted">
            The merge would be refused at an earlier schema change, so this one was not checked.
          </span>
        )}
        {result?.status === SchemaChangeImpactStatus.FAILED && (
          <span className="break-words text-foreground-muted">
            The last check could not finish{result.error ? `: ${result.error}` : "."}
          </span>
        )}
        {step?.target_version != null && (
          <span className="text-foreground-muted text-xs">
            Would become revision{" "}
            <span className="font-mono">{formatSchemaChangeVersion(step.target_version)}</span> on{" "}
            {mainBranchName}
          </span>
        )}
        {result && (
          <CheckTime result={result} branchName={change.branch} mainBranchName={mainBranchName} />
        )}
        {!isMergeCheckShown && isMerged && (
          <span className="text-foreground-muted text-xs">
            {change.branch} is merged into {mainBranchName}, so its merge cannot be checked again.
          </span>
        )}
        {calculate.error && <CheckMergeStartError error={calculate.error} />}
      </div>
      {!isMergeCheckShown && !isMerged && (
        <CheckMergeButton
          result={result}
          mainBranchName={mainBranchName}
          isPending={calculate.isPending}
          onPress={() => calculate.mutate({ branch: change.branch })}
        />
      )}
    </SummaryRow>
  );
}
