import Content from "@/shared/components/layout/content";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { SchemaChangesView } from "@/entities/schema-changes/ui/schema-changes-view";

export function SchemaMigrationsPage() {
  const { currentBranch } = useCurrentBranch();

  return (
    <Content.Card className="flex min-h-0 grow flex-col overflow-hidden">
      <Content.CardTitle
        title="Schema migrations"
        description={
          <>
            Each schema change of{" "}
            <span className="font-mono text-foreground text-xs">{currentBranch.name}</span>, with
            its operations and migrations.
          </>
        }
      />
      <div className="flex min-h-0 grow flex-col overflow-y-auto bg-content">
        <SchemaChangesView branchName={currentBranch.name} />
      </div>
    </Content.Card>
  );
}
