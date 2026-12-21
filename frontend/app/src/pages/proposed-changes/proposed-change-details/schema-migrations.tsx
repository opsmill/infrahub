import { usePreMergeRun } from "@/entities/diff/ui/queries/pre-merge-run";
import { useProposedChangeOutlet } from "@/entities/proposed-changes/ui/routing/use-proposed-change-outlet";
import { SchemaMigrationsTabContent } from "@/entities/schema-changes/ui/schema-migrations-tab-content";

export function Component() {
  const { sourceBranch, proposedChangeData } = useProposedChangeOutlet();
  const run = usePreMergeRun(proposedChangeData.id);
  return (
    <>
      {run && !run.stopped && !run.wasRunning && (
        <p role="status" className="bg-info-surface px-4 py-2 text-sm">
          Waiting for pre-merge checks. Any result below is from the previous check.
        </p>
      )}
      <SchemaMigrationsTabContent branchName={sourceBranch} scope="MERGE" />
    </>
  );
}
