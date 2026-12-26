import React from "react";

import type {
  SchemaChangeHistoryScope,
  SchemaChangeSummary,
} from "@/entities/schema-changes/domain/model/schema-change";
import { getLoadedSchemaChanges } from "@/entities/schema-changes/domain/rules/schema-change-history";
import { useGetSchemaChanges } from "@/entities/schema-changes/ui/queries/get-schema-changes.query";

interface SchemaChangeHistory {
  scope: SchemaChangeHistoryScope;
  query: ReturnType<typeof useGetSchemaChanges>;
}

const SchemaChangeHistoryContext = React.createContext<SchemaChangeHistory | null>(null);

interface ProviderProps {
  branchName: string;
  children: React.ReactNode;
}

export function SchemaChangeHistoryProvider({
  branchName,
  scope,
  children,
}: ProviderProps & { scope: SchemaChangeHistoryScope }) {
  const query = useGetSchemaChanges({ branchName, scope });
  return (
    <SchemaChangeHistoryContext value={{ scope, query }}>{children}</SchemaChangeHistoryContext>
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
