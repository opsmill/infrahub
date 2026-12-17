import React from "react";

// The branch whose schema changes a view shows, which a branch or a proposed change sets apart from the current branch.
const SchemaChangesBranchContext = React.createContext<string | null>(null);

export function SchemaChangesBranchProvider({
  branchName,
  children,
}: {
  branchName: string;
  children: React.ReactNode;
}) {
  return <SchemaChangesBranchContext value={branchName}>{children}</SchemaChangesBranchContext>;
}

export function useSchemaChangesBranchName(): string {
  const branchName = React.use(SchemaChangesBranchContext);
  if (branchName === null) {
    throw new Error(
      "useSchemaChangesBranchName must be used within a SchemaChangesBranchProvider."
    );
  }
  return branchName;
}
