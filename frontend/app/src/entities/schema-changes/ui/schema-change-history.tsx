import React from "react";

import type { SchemaChangeSummary } from "@/entities/schema-changes/domain/model/schema-change";
import { getLoadedSchemaChanges } from "@/entities/schema-changes/domain/rules/schema-change-history";
import { useGetSchemaChanges } from "@/entities/schema-changes/ui/queries/get-schema-changes.query";
import { useGetSchemaChangesToMerge } from "@/entities/schema-changes/ui/queries/get-schema-changes-to-merge.query";

/**
 * Which schema changes a view lists: every schema change of the branch with its staged one first,
 * or only those that a merge of the branch applies to the default branch, as a proposed change does.
 */
export type SchemaChangeHistoryScope = "BRANCH" | "MERGE";

interface SchemaChangeHistory {
  scope: SchemaChangeHistoryScope;
  query: ReturnType<typeof useGetSchemaChanges> | ReturnType<typeof useGetSchemaChangesToMerge>;
}

const SchemaChangeHistoryContext = React.createContext<SchemaChangeHistory | null>(null);

interface ProviderProps {
  branchName: string;
  children: React.ReactNode;
}

function BranchHistoryProvider({ branchName, children }: ProviderProps) {
  const query = useGetSchemaChanges({ branchName });
  return (
    <SchemaChangeHistoryContext value={{ scope: "BRANCH", query }}>
      {children}
    </SchemaChangeHistoryContext>
  );
}

function MergeHistoryProvider({ branchName, children }: ProviderProps) {
  const query = useGetSchemaChangesToMerge({ branchName });
  return (
    <SchemaChangeHistoryContext value={{ scope: "MERGE", query }}>
      {children}
    </SchemaChangeHistoryContext>
  );
}

/** The history that every part of the view reads, so the list, the band and the last merge read the same pages. */
export function SchemaChangeHistoryProvider({
  scope,
  ...props
}: ProviderProps & { scope: SchemaChangeHistoryScope }) {
  return scope === "MERGE" ? (
    <MergeHistoryProvider {...props} />
  ) : (
    <BranchHistoryProvider {...props} />
  );
}

export function useSchemaChangeHistory(): SchemaChangeHistory {
  const history = React.use(SchemaChangeHistoryContext);
  if (!history)
    throw new Error("useSchemaChangeHistory must be used within SchemaChangeHistoryProvider");
  return history;
}

/** The schema changes of the pages of the history that the view has read. */
export function useLoadedSchemaChanges(): SchemaChangeSummary[] {
  const { data } = useSchemaChangeHistory().query;
  return data ? getLoadedSchemaChanges(data.pages) : [];
}

/** How the sentences of the view name its branch: "the branch" inside a proposed change, which names it in its header, else "this branch". */
export function useBranchReference(): string {
  return useSchemaChangeHistory().scope === "MERGE" ? "the branch" : "this branch";
}
