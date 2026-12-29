import React from "react";

import type { BeforeMergeResult } from "@/entities/schema-changes/domain/model/before-merge-result";
import type { SchemaChangeSummary } from "@/entities/schema-changes/domain/model/schema-change";
import {
  getRevisionOnMain,
  type RevisionOnMain,
} from "@/entities/schema-changes/domain/rules/before-merge-result";
import { useMergeIntoMain } from "@/entities/schema-changes/ui/hooks/use-merge-into-main";
import { useStartMergeCheck } from "@/entities/schema-changes/ui/hooks/use-start-merge-check";
import { useGetBeforeMergeResult } from "@/entities/schema-changes/ui/queries/get-before-merge-result.query";

export interface ResultOnMain {
  /** The last check of a merge of the branch into the default branch; null when none is stored. */
  result: BeforeMergeResult | null;
  /** The branch that the merge would change, which holds the objects that would fail. */
  mainBranchName: string;
}

interface MergeCheckContextValue {
  merge: ReturnType<typeof useMergeIntoMain>;
  query: ReturnType<typeof useGetBeforeMergeResult>;
  check: ReturnType<typeof useStartMergeCheck>;
  isShownWhenNotChecked: boolean;
}

const ResultOnMainContext = React.createContext<MergeCheckContextValue | null>(null);

export function useMergeCheck() {
  const value = React.use(ResultOnMainContext);
  if (!value) throw new Error("Pre-merge schema checks require ResultOnMainProvider");
  return value;
}

interface ResultOnMainProviderProps {
  /** The branch whose merge was checked. */
  branchName: string;
  /** Whether the views say that the merge was not checked when no result is stored, as a proposed change does. */
  isShownWhenNotChecked: boolean;
  children: React.ReactNode;
}

/** The result of the merge of the branch into the default branch, for every view inside. */
export function ResultOnMainProvider({
  branchName,
  isShownWhenNotChecked,
  children,
}: ResultOnMainProviderProps) {
  // A merged branch, like the default branch, has no merge left to check, so it shows no result.
  const merge = useMergeIntoMain(branchName);
  const isOpen = merge.state === "OPEN";
  const query = useGetBeforeMergeResult({ branchName }, { enabled: isOpen });

  const check = useStartMergeCheck(branchName, query.data);
  return (
    <ResultOnMainContext value={{ merge, query, check, isShownWhenNotChecked }}>
      {children}
    </ResultOnMainContext>
  );
}

/** The result of the merge into the default branch, or null when the view shows none. */
export function useResultOnMain(): ResultOnMain | null {
  const { merge, query, isShownWhenNotChecked } = useMergeCheck();
  const result = query.data;
  return merge.state === "OPEN" &&
    result !== undefined &&
    (result !== null || isShownWhenNotChecked)
    ? { result, mainBranchName: merge.mainBranchName }
    : null;
}

/** What the merge into the default branch would do with a revision of the branch, or null when the view shows nothing. */
export function useRevisionOnMain(
  revision: Pick<SchemaChangeSummary, "id" | "status">
): (RevisionOnMain & { mainBranchName: string; result: BeforeMergeResult | null }) | null {
  const resultOnMain = useResultOnMain();
  if (!resultOnMain) return null;

  const onMain = getRevisionOnMain(resultOnMain.result, revision);
  return onMain ? { ...onMain, ...resultOnMain } : null;
}
