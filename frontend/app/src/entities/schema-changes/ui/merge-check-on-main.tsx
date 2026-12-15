import { Button } from "@infrahub/ui";

import { Icon } from "@/shared/components/display/icon";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";
import { classNames } from "@/shared/utils/common";
import { pluralize } from "@/shared/utils/string";

import { useDefaultBranch } from "@/entities/branches/ui/hooks/use-default-branch";
import type { BeforeMergeResult } from "@/entities/schema-changes/domain/model/before-merge-result";
import {
  countResultFailingNodes,
  getMergeCheckState,
  type MergeCheckState,
} from "@/entities/schema-changes/domain/rules/before-merge-result";
import { CheckTime } from "@/entities/schema-changes/ui/on-main-summary-row";
import { useCalculateBeforeMergeResult } from "@/entities/schema-changes/ui/queries/calculate-before-merge-result.mutation";
import { useGetBeforeMergeResult } from "@/entities/schema-changes/ui/queries/get-before-merge-result.query";
import { MERGE_CHECK_LOOK } from "@/entities/schema-changes/ui/result-on-main.view";
import { STATUS_TONE_TEXT } from "@/entities/schema-changes/ui/schema-change.view";
import { SchemaChangeLoadFailed } from "@/entities/schema-changes/ui/schema-change-load-failed";

export function getMergeCheckTitle(
  state: MergeCheckState,
  result: BeforeMergeResult | null,
  main: string
): string {
  switch (state) {
    case "NOT_CHECKED":
      return `The merge into ${main} is not checked`;
    case "CHECKING":
      return `Checking the merge into ${main}…`;
    case "CHECK_FAILED":
      return `The check of the merge into ${main} could not finish`;
    case "REFUSED":
      return `The merge into ${main} would be refused`;
    case "WOULD_FAIL": {
      const failing = result ? countResultFailingNodes(result) : 0;
      return failing > 0
        ? `The merge into ${main} would fail · ${pluralize(failing, "object")}`
        : `The merge into ${main} would fail`;
    }
    case "PASSES":
      return `The merge into ${main} passes`;
  }
}

interface MergeCheckOnMainProps {
  /** The branch whose merge into the default branch is checked. */
  branchName: string;
}

/** The result of the whole merge of the branch into the default branch, with a button that checks it again. */
export function MergeCheckOnMain({ branchName }: MergeCheckOnMainProps) {
  const defaultBranch = useDefaultBranch();
  const {
    data: result,
    error,
    refetch,
  } = useGetBeforeMergeResult(
    { branchName },
    { enabled: !!defaultBranch && branchName !== defaultBranch.name }
  );
  const calculate = useCalculateBeforeMergeResult();

  if (!defaultBranch || branchName === defaultBranch.name) return null;
  const main = defaultBranch.name;

  if (error) {
    return (
      <SchemaChangeLoadFailed
        className="border-b px-4 py-2"
        message={`Could not load the check of the merge into ${main}: ${error.message}`}
        onRetry={refetch}
      />
    );
  }
  if (result === undefined) {
    return (
      <LoadingIndicator
        message={`Loading the check of the merge into ${main}...`}
        className="justify-start border-b px-4 py-2"
      />
    );
  }

  const state = getMergeCheckState(result);
  const { icon, tone } = MERGE_CHECK_LOOK[state];

  return (
    <section
      aria-label={`Check of the merge into ${main}`}
      className="flex flex-wrap items-start gap-x-3 gap-y-2 border-b px-4 py-2.5 text-sm"
    >
      <Icon
        icon={icon}
        aria-hidden="true"
        className={classNames("mt-0.5 size-4 shrink-0", STATUS_TONE_TEXT[tone])}
      />
      <div className="flex min-w-0 grow basis-72 flex-col gap-0.5">
        <span className={classNames("font-semibold", STATUS_TONE_TEXT[tone])}>
          {getMergeCheckTitle(state, result, main)}
        </span>
        {result?.refusals.map((refusal) => (
          <span key={refusal} className="break-words">
            {refusal}
          </span>
        ))}
        {state === "CHECK_FAILED" && result?.error && (
          <span className="break-words text-foreground-muted">{result.error}</span>
        )}
        {state === "NOT_CHECKED" && (
          <span className="text-foreground-muted">
            Check it to view what the merge would run and validate on the data of {main}.
          </span>
        )}
        {result && <CheckTime result={result} branchName={branchName} mainBranchName={main} />}
        {calculate.error && (
          <span role="alert" className="text-danger">
            Could not start the check: {calculate.error.message}
          </span>
        )}
      </div>
      <Button
        variant="outline"
        size="xs"
        isDisabled={state === "CHECKING"}
        isPending={calculate.isPending}
        onPress={() => calculate.mutate({ branch: branchName })}
      >
        <Icon icon="mdi:reload" aria-hidden="true" />
        {result ? "Check again" : "Check the merge"}
      </Button>
    </section>
  );
}
