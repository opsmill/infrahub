import { ScrollArea } from "@infrahub/ui";

import { Row } from "@/shared/components/container";

import { ArtifactsTab } from "./artifacts-tab";
import { ChecksTab } from "./checks-tab";
import { DataTab } from "./data-tab";
import { FilesTab } from "./files-tab";
import { OverviewTab } from "./overview-tab";
import { SchemaMigrationsTab } from "./schema-migrations-tab";
import { SchemaTab } from "./schema-tab";
import { TasksTab } from "./tasks-tab";

export interface ProposedChangeTabsProps {
  showSchemaCheck: boolean;
  sourceBranch: string;
  proposedChangeId: string;
}

export function ProposedChangeTabs({
  sourceBranch,
  proposedChangeId,
  showSchemaCheck,
}: ProposedChangeTabsProps) {
  return (
    <ScrollArea type="auto" scrollX scrollY={false} className="shrink-0 border-b">
      <nav aria-label="Tabs" className="pb-1">
        <Row className="items-end gap-4 px-4">
          <OverviewTab proposedChangeId={proposedChangeId} />
          <DataTab sourceBranch={sourceBranch} proposedChangeId={proposedChangeId} />
          <FilesTab sourceBranch={sourceBranch} proposedChangeId={proposedChangeId} />
          <ArtifactsTab sourceBranch={sourceBranch} proposedChangeId={proposedChangeId} />
          <SchemaTab sourceBranch={sourceBranch} proposedChangeId={proposedChangeId} />
          <SchemaMigrationsTab sourceBranch={sourceBranch} proposedChangeId={proposedChangeId} />
          <ChecksTab
            showSchemaCheck={showSchemaCheck}
            sourceBranch={sourceBranch}
            proposedChangeId={proposedChangeId}
          />
          <TasksTab proposedChangeId={proposedChangeId} />
        </Row>
      </nav>
    </ScrollArea>
  );
}
