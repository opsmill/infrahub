import {
  SchemaChangeImpactStatus,
  SchemaChangeStepStatus,
} from "@/shared/api/graphql/generated/types";
import { Icon } from "@/shared/components/display/icon";
import { classNames } from "@/shared/utils/common";

import type { BeforeMergeResult } from "@/entities/schema-changes/domain/model/before-merge-result";
import type { SchemaChangeDetail } from "@/entities/schema-changes/domain/model/schema-change";
import { getRevisionOnMain } from "@/entities/schema-changes/domain/rules/before-merge-result";
import { formatSchemaChangeVersion } from "@/entities/schema-changes/domain/rules/schema-change-history";
import { useMergeIntoMain } from "@/entities/schema-changes/ui/hooks/use-merge-into-main";
import { CalculationStage } from "@/entities/schema-changes/ui/impact-calculation";
import { OutOfDateText } from "@/entities/schema-changes/ui/out-of-date-text";
import { useGetBeforeMergeResult } from "@/entities/schema-changes/ui/queries/get-before-merge-result.query";
import {
  getRevisionOnMainText,
  OUT_OF_DATE_LOOK,
  REVISION_ON_MAIN_LOOK,
} from "@/entities/schema-changes/ui/result-on-main.view";
import { STATUS_TONE_TEXT } from "@/entities/schema-changes/ui/schema-change.view";
import { useBranchReference } from "@/entities/schema-changes/ui/schema-change-history";
import { SummaryRow } from "@/entities/schema-changes/ui/schema-change-summary-parts";

/** The stage of a running check, and whether the schema changed after the check; the band gives its time. */
function CheckState({
  result,
  mainBranchName,
}: {
  result: BeforeMergeResult;
  mainBranchName: string;
}) {
  const here = useBranchReference();
  return (
    <>
      <CalculationStage calculation={result} />
      {result.out_of_date && (
        <span className="inline-flex items-start gap-1 text-warning text-xs">
          <Icon icon={OUT_OF_DATE_LOOK.icon} aria-hidden="true" className="mt-0.5 shrink-0" />
          <span>
            <OutOfDateText here={here} mainBranchName={mainBranchName} />
          </span>
        </span>
      )}
    </>
  );
}

/** A line of the summary of an applied revision: what the merge into the default branch would do with it. */
export function OnMainSummaryRow({ change }: { change: SchemaChangeDetail }) {
  const merge = useMergeIntoMain(change.branch);
  const { data: result } = useGetBeforeMergeResult(
    { branchName: change.branch },
    { enabled: merge.state === "OPEN" }
  );
  if (merge.state !== "OPEN" || result === undefined) return null;

  // Null for a revision that no merge takes, such as a staged one, which has its own impact.
  const onMain = getRevisionOnMain(result, change);
  if (!onMain) return null;

  const { mainBranchName } = merge;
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
            The merge stops at an earlier schema change.
          </span>
        )}
        {result?.status === SchemaChangeImpactStatus.FAILED && (
          <span className="break-words text-foreground-muted">
            The last check could not finish{result.error ? `: ${result.error}` : "."}
          </span>
        )}
        {step?.target_version != null && (
          <span className="text-foreground-muted text-xs">
            Becomes{" "}
            <span className="font-mono">{formatSchemaChangeVersion(step.target_version)}</span> on{" "}
            {mainBranchName}
          </span>
        )}
        {result && <CheckState result={result} mainBranchName={mainBranchName} />}
      </div>
    </SummaryRow>
  );
}
