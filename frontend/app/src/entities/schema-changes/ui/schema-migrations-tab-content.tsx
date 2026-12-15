import { Icon } from "@/shared/components/display/icon";
import { Link } from "@/shared/components/ui/link";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { useDefaultBranch } from "@/entities/branches/ui/hooks/use-default-branch";
import { MergeCheckOnMain } from "@/entities/schema-changes/ui/merge-check-on-main";
import { SchemaChangesView } from "@/entities/schema-changes/ui/schema-changes-view";
import { SchemaMigrationsIntro } from "@/entities/schema-changes/ui/schema-migrations-intro";

interface SchemaMigrationsTabContentProps {
  branchName: string;
  /** The tab that compares the schema of the branch with the default branch. */
  schemaDiffUrl: string;
  /** Whether the tab lists the staged schema change of the branch. Default true. */
  includeStaged?: boolean;
  /** Whether the tab shows the check of the merge into the default branch even when none is stored, as a proposed change does. Default false. */
  isMergeCheckExpected?: boolean;
}

export function SchemaMigrationsTabContent({
  branchName,
  schemaDiffUrl,
  includeStaged = true,
  isMergeCheckExpected = false,
}: SchemaMigrationsTabContentProps) {
  const defaultBranch = useDefaultBranch();
  const { isAuthenticated } = useAuth();

  return (
    // As tall as the space under the tabs, so the history and the schema change scroll apart.
    <div className="flex h-page-body-tabs flex-col overflow-hidden bg-content">
      <SchemaMigrationsIntro>
        <span>
          {includeStaged
            ? "Each schema change of this branch, with its operations and migrations."
            : "Each schema change of this branch, except a staged schema, with its operations and migrations."}
        </span>
        <Link to={schemaDiffUrl} className="inline-flex items-center gap-1 text-foreground">
          <Icon icon="mdi:compare-horizontal" className="size-4 shrink-0" aria-hidden />
          Compare the schema with {defaultBranch?.name ?? "the default branch"}
        </Link>
      </SchemaMigrationsIntro>
      {isMergeCheckExpected && isAuthenticated && <MergeCheckOnMain branchName={branchName} />}
      <SchemaChangesView
        branchName={branchName}
        includeStaged={includeStaged}
        isMergeCheckExpected={isMergeCheckExpected}
      />
    </div>
  );
}
