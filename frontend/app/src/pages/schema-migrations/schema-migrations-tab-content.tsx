import type { SchemaChangeHistoryScope } from "@/entities/schema-changes/domain/model/schema-change";
import { SchemaChangesView } from "@/entities/schema-changes/ui/schema-changes-view";

import { SchemaRebaseButton } from "./schema-rebase-button";

interface SchemaMigrationsTabContentProps {
  branchName: string;
  scope?: SchemaChangeHistoryScope;
}

export function SchemaMigrationsTabContent({
  branchName,
  scope = "BRANCH",
}: SchemaMigrationsTabContentProps) {
  return (
    // One scrolling area as tall as the space under the tabs: the header scrolls away, then the history and the schema change fill it.
    <div data-fills-page className="flex min-h-0 grow flex-col overflow-y-auto bg-content">
      <SchemaChangesView
        rebaseAction={<SchemaRebaseButton branchName={branchName} />}
        branchName={branchName}
        scope={scope}
        intro={scope === "BRANCH" ? "Schema revisions on this branch, newest first." : undefined}
      />
    </div>
  );
}
