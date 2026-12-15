import { createContext, type ReactNode, use } from "react";

import { useDefaultBranch } from "@/entities/branches/ui/hooks/use-default-branch";
import type { BeforeMergeResult } from "@/entities/schema-changes/domain/model/before-merge-result";
import type { SchemaChangeSummary } from "@/entities/schema-changes/domain/model/schema-change";
import {
  getRevisionOnMain,
  type RevisionOnMain,
} from "@/entities/schema-changes/domain/rules/before-merge-result";
import { useGetBeforeMergeResult } from "@/entities/schema-changes/ui/queries/get-before-merge-result.query";

export interface ResultOnMain {
  /** The last check of a merge of the branch into the default branch; null when none is stored. */
  result: BeforeMergeResult | null;
  /** The branch that the merge would change, which holds the objects that would fail. */
  mainBranchName: string;
}

const ResultOnMainContext = createContext<ResultOnMain | null>(null);

// Whether the view shows the check of the whole merge above the history, with its own button to check again.
const IsMergeCheckShownContext = createContext(false);

interface ResultOnMainProviderProps {
  /** The branch whose merge was checked. */
  branchName: string;
  /** Whether the views say that the merge was not checked when no result is stored, as a proposed change does. */
  isShownWhenNotChecked: boolean;
  children: ReactNode;
}

/** The result of the merge of the branch into the default branch, for every view inside. */
export function ResultOnMainProvider({
  branchName,
  isShownWhenNotChecked,
  children,
}: ResultOnMainProviderProps) {
  const defaultBranch = useDefaultBranch();
  // The default branch merges into no other branch, so it has no result.
  const isMergeable = !!defaultBranch && branchName !== defaultBranch.name;
  const { data: result } = useGetBeforeMergeResult({ branchName }, { enabled: isMergeable });

  const value: ResultOnMain | null =
    isMergeable && result !== undefined && (result !== null || isShownWhenNotChecked)
      ? { result, mainBranchName: defaultBranch.name }
      : null;

  return (
    <IsMergeCheckShownContext value={isShownWhenNotChecked}>
      <ResultOnMainContext value={value}>{children}</ResultOnMainContext>
    </IsMergeCheckShownContext>
  );
}

/** Whether the view shows the check of the whole merge, as a proposed change does. */
export function useIsMergeCheckShown(): boolean {
  return use(IsMergeCheckShownContext);
}

/** The result of the merge into the default branch, or null when the view shows none. */
export function useResultOnMain(): ResultOnMain | null {
  return use(ResultOnMainContext);
}

/** What the merge into the default branch would do with a revision of the branch, or null when the view shows nothing. */
export function useRevisionOnMain(
  revision: Pick<SchemaChangeSummary, "id" | "version" | "status">,
  branchName: string
): (RevisionOnMain & { mainBranchName: string; result: BeforeMergeResult | null }) | null {
  const resultOnMain = useResultOnMain();
  if (!resultOnMain) return null;

  const onMain = getRevisionOnMain(resultOnMain.result, { ...revision, branch: branchName });
  return onMain ? { ...onMain, ...resultOnMain } : null;
}
