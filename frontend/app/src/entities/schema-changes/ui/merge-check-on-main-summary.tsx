import { Icon } from "@/shared/components/display/icon";
import { Link } from "@/shared/components/ui/link";
import { classNames } from "@/shared/utils/common";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { useDefaultBranch } from "@/entities/branches/ui/hooks/use-default-branch";
import { getMergeCheckState } from "@/entities/schema-changes/domain/rules/before-merge-result";
import { getMergeCheckTitle } from "@/entities/schema-changes/ui/merge-check-on-main";
import { CheckTime } from "@/entities/schema-changes/ui/on-main-summary-row";
import { useGetBeforeMergeResult } from "@/entities/schema-changes/ui/queries/get-before-merge-result.query";
import { MERGE_CHECK_LOOK } from "@/entities/schema-changes/ui/result-on-main.view";
import { STATUS_TONE_TEXT } from "@/entities/schema-changes/ui/schema-change.view";

interface MergeCheckOnMainSummaryProps {
  /** The branch whose merge into the default branch is checked. */
  branchName: string;
  /** The page that shows the check for each schema change and operation. */
  detailsUrl: string;
}

/** The result of the merge of the branch into the default branch in one line, linked to its details. */
export function MergeCheckOnMainSummary({ branchName, detailsUrl }: MergeCheckOnMainSummaryProps) {
  const { isAuthenticated } = useAuth();
  const defaultBranch = useDefaultBranch();
  const isMergeable = isAuthenticated && !!defaultBranch && branchName !== defaultBranch.name;
  const { data: result, error } = useGetBeforeMergeResult({ branchName }, { enabled: isMergeable });

  if (!isMergeable || !defaultBranch) return "-";
  if (error) {
    return <span className="text-danger">Could not load the check: {error.message}</span>;
  }
  if (result === undefined) return <span className="text-foreground-muted">Loading...</span>;

  const state = getMergeCheckState(result);
  const { icon, tone } = MERGE_CHECK_LOOK[state];

  return (
    <span className="flex flex-col items-start gap-0.5">
      <Link
        to={detailsUrl}
        className={classNames("inline-flex items-start gap-1", STATUS_TONE_TEXT[tone])}
      >
        <Icon icon={icon} aria-hidden="true" className="mt-0.5 shrink-0" />
        {getMergeCheckTitle(state, result, defaultBranch.name)}
      </Link>
      {result && (
        <CheckTime result={result} branchName={branchName} mainBranchName={defaultBranch.name} />
      )}
    </span>
  );
}
