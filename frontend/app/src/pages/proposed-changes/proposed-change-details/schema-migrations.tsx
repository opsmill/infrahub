import { SchemaMigrationsTabContent } from "@/pages/schema-migrations/schema-migrations-tab-content";

import { usePreMergeRun } from "@/entities/diff/ui/queries/pre-merge-run";
import { useProposedChangeOutlet } from "@/entities/proposed-changes/ui/routing/use-proposed-change-outlet";

export function Component() {
  const { sourceBranch, proposedChangeData } = useProposedChangeOutlet();
  const run = usePreMergeRun(proposedChangeData.id);
  return (
    <>
      {run && !run.stopped && !run.wasRunning && (
        <p role="status" className="bg-info-surface px-4 py-2 text-sm">
          Waiting for pre-merge schema checks. Any results below are from the previous calculation.
        </p>
      )}
      <SchemaMigrationsTabContent branchName={sourceBranch} scope="MERGE" />
    </>
  );
}
