import Content from "@/shared/components/layout/content";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { SchemaChangesView } from "@/entities/schema-changes/ui/schema-changes-view";
import { SchemaMigrationsIntro } from "@/entities/schema-changes/ui/schema-migrations-intro";

export function SchemaMigrationsPage() {
  const { currentBranch } = useCurrentBranch();

  return (
    <Content.Card className="flex min-h-0 grow flex-col overflow-hidden">
      <Content.CardTitle title="Schema migrations" />
      {/* One scrolling area: the header scrolls away, then the history and the schema change fill it. */}
      <div className="flex min-h-0 grow flex-col overflow-y-auto bg-content">
        <SchemaChangesView
          branchName={currentBranch.name}
          intro={
            <SchemaMigrationsIntro>
              <span>
                Each schema change of{" "}
                <span className="wrap-anywhere font-mono text-foreground text-xs">
                  {currentBranch.name}
                </span>
                , with its operations and migrations.
              </span>
            </SchemaMigrationsIntro>
          }
        />
      </div>
    </Content.Card>
  );
}
