import { Icon } from "@/shared/components/display/icon";
import { Link } from "@/shared/components/ui/link";

import { useDefaultBranch } from "@/entities/branches/ui/hooks/use-default-branch";
import { SchemaChangesView } from "@/entities/schema-changes/ui/schema-changes-view";
import { SchemaMigrationsIntro } from "@/entities/schema-changes/ui/schema-migrations-intro";

interface SchemaMigrationsTabContentProps {
  branchName: string;
  /** The tab that compares the schema of the branch with the default branch. */
  schemaDiffUrl: string;
  /** Whether the tab lists the staged schema change of the branch. Default true. */
  includeStaged?: boolean;
  /** Whether each schema change says that the merge into the default branch was not checked when no check is stored, as a proposed change does. Default false. */
  isMergeCheckExpected?: boolean;
}

export function SchemaMigrationsTabContent({
  branchName,
  schemaDiffUrl,
  includeStaged = true,
  isMergeCheckExpected = false,
}: SchemaMigrationsTabContentProps) {
  const defaultBranch = useDefaultBranch();

  return (
    // One scrolling area as tall as the space under the tabs: the header scrolls away, then the history and the schema change fill it.
    <div data-fills-page className="flex min-h-0 grow flex-col overflow-y-auto bg-content">
      <SchemaChangesView
        branchName={branchName}
        includeStaged={includeStaged}
        isMergeCheckExpected={isMergeCheckExpected}
        hasMergeEntry={isMergeCheckExpected}
        intro={
          <SchemaMigrationsIntro>
            <span>
              {isMergeCheckExpected
                ? `The schema changes of this branch that the merge applies to ${defaultBranch?.name ?? "the default branch"}, with their result there.`
                : "Each schema change of this branch, with its operations and migrations."}
            </span>
            <Link to={schemaDiffUrl} className="inline-flex items-center gap-1 text-foreground">
              <Icon icon="mdi:compare-horizontal" className="size-4 shrink-0" aria-hidden />
              Compare the schema with {defaultBranch?.name ?? "the default branch"}
            </Link>
          </SchemaMigrationsIntro>
        }
      />
    </div>
  );
}
