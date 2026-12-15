import { Card } from "@infrahub/ui";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { SchemaChangesView } from "@/entities/schema-changes/ui/schema-changes-view";

export function SchemaMigrationsPage() {
  const { currentBranch } = useCurrentBranch();

  return (
    <Card className="flex min-h-0 grow flex-col gap-0 overflow-hidden p-0">
      <header className="flex flex-col gap-1 border-b px-4 py-4 sm:px-6">
        <h1 className="font-semibold text-lg">Schema migrations</h1>
        <p className="text-foreground-muted text-sm">
          Every schema change of{" "}
          <span className="break-all font-mono text-xs">{currentBranch.name}</span>, the newest
          first.
        </p>
      </header>
      <SchemaChangesView branchName={currentBranch.name} />
    </Card>
  );
}
