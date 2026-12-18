import { useDefaultBranch } from "@/entities/branches/ui/hooks/use-default-branch";
import type { SchemaChangeHistoryScope } from "@/entities/schema-changes/ui/schema-change-history";
import { SchemaChangesView } from "@/entities/schema-changes/ui/schema-changes-view";
import { SchemaMigrationsIntro } from "@/entities/schema-changes/ui/schema-migrations-intro";

interface SchemaMigrationsTabContentProps {
  branchName: string;
  /** Which schema changes the tab lists. Default every schema change of the branch. */
  scope?: SchemaChangeHistoryScope;
}

export function SchemaMigrationsTabContent({
  branchName,
  scope = "BRANCH",
}: SchemaMigrationsTabContentProps) {
  const defaultBranch = useDefaultBranch();

  return (
    // One scrolling area as tall as the space under the tabs: the header scrolls away, then the history and the schema change fill it.
    <div data-fills-page className="flex min-h-0 grow flex-col overflow-y-auto bg-content">
      <SchemaChangesView
        branchName={branchName}
        scope={scope}
        intro={
          <SchemaMigrationsIntro>
            <span>
              {scope === "MERGE"
                ? `The schema changes of this branch that the merge applies to ${defaultBranch?.name ?? "the default branch"}, with their result there.`
                : "Each schema change of this branch, with its operations and migrations."}
            </span>
          </SchemaMigrationsIntro>
        }
      />
    </div>
  );
}
