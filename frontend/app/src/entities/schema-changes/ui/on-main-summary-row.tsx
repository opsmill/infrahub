import {
  SchemaChangeImpactStatus,
  SchemaChangeStepStatus,
} from "@/shared/api/graphql/generated/types";
import { classNames } from "@/shared/utils/common";

import type { BeforeMergeResult } from "@/entities/schema-changes/domain/model/before-merge-result";
import type { SchemaChangeDetail } from "@/entities/schema-changes/domain/model/schema-change";
import { getRevisionOnMain } from "@/entities/schema-changes/domain/rules/before-merge-result";
import { getCalculationWarning } from "@/entities/schema-changes/domain/rules/impact-calculation";
import { formatSchemaChangeVersion } from "@/entities/schema-changes/domain/rules/schema-change-history";
import { CalculationStage } from "@/entities/schema-changes/ui/impact-calculation";
import { OutOfDateText } from "@/entities/schema-changes/ui/out-of-date-text";
import { getRevisionOnMainView } from "@/entities/schema-changes/ui/result-on-main.view";
import { STATUS_TONE_TEXT } from "@/entities/schema-changes/ui/schema-change.view";
import { useBranchReference } from "@/entities/schema-changes/ui/schema-change-history";
import { SummaryRow } from "@/entities/schema-changes/ui/schema-change-summary-parts";

import { useMergeCheck } from "./result-on-main";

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
      {getCalculationWarning(result) === "OUT_OF_DATE" && (
        <OutOfDateText here={here} mainBranchName={mainBranchName} />
      )}
    </>
  );
}

/** A line of the summary of an applied revision: what the merge into the default branch would do with it. */
export function OnMainSummaryRow({ change }: { change: SchemaChangeDetail }) {
  const {
    merge,
    query: { data: result },
  } = useMergeCheck();
  if (merge.state !== "OPEN" || result === undefined) return null;

  // Null for a revision that no merge takes, such as a staged one, which has its own impact.
  const onMain = getRevisionOnMain(result, change);
  if (!onMain) return null;

  const { mainBranchName } = merge;
  const { step } = onMain;
  const { icon, tone, text } = getRevisionOnMainView(onMain, mainBranchName, result);
  const isRefusedEarlier = step?.status === SchemaChangeStepStatus.NOT_CHECKED;

  return (
    <SummaryRow icon={icon} iconClassName={STATUS_TONE_TEXT[tone]}>
      <div className="flex min-w-0 grow basis-72 flex-col gap-0.5">
        <span className={classNames("font-semibold", STATUS_TONE_TEXT[tone])}>{text}</span>
        {step?.error && <span className="break-words">{step.error}</span>}
        {isRefusedEarlier && (
          <span className="text-foreground-muted">
            The merge would stop at an earlier schema revision.
          </span>
        )}
        {result?.status === SchemaChangeImpactStatus.FAILED && (
          <span className="break-words text-foreground-muted">
            The pre-merge schema checks could not finish{result.error ? `: ${result.error}` : "."}
          </span>
        )}
        {step?.target_version != null && (
          <span className="text-xs text-foreground-muted">
            Would become schema revision{" "}
            <span className="font-mono">{formatSchemaChangeVersion(step.target_version)}</span> on{" "}
            {mainBranchName}
          </span>
        )}
        {result && <CheckState result={result} mainBranchName={mainBranchName} />}
      </div>
    </SummaryRow>
  );
}
