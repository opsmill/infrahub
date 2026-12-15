import { Icon } from "@/shared/components/display/icon";
import { Link } from "@/shared/components/ui/link";

import { useDefaultBranch } from "@/entities/branches/ui/hooks/use-default-branch";
import { SchemaChangesView } from "@/entities/schema-changes/ui/schema-changes-view";

interface SchemaChangesTabContentProps {
  branchName: string;
  /** The tab that compares the schema of the branch with the default branch. */
  schemaDiffUrl: string;
}

export function SchemaChangesTabContent({
  branchName,
  schemaDiffUrl,
}: SchemaChangesTabContentProps) {
  const defaultBranch = useDefaultBranch();

  return (
    // As tall as the space under the tabs, so the history and the schema change scroll apart.
    <div className="flex h-page-body-tabs flex-col overflow-hidden">
      <p className="flex flex-wrap items-center gap-x-2 gap-y-1 border-b bg-content-muted px-4 py-2 text-foreground-muted text-sm">
        Each schema change of this branch, with its operations and migrations.
        <Link to={schemaDiffUrl} className="inline-flex items-center gap-1 text-foreground">
          <Icon icon="mdi:compare-horizontal" className="size-4" aria-hidden />
          Compare the schema with {defaultBranch?.name ?? "the default branch"}
        </Link>
      </p>
      <SchemaChangesView branchName={branchName} />
    </div>
  );
}
