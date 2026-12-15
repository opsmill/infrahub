import { getProposedChangeDetailsUrl } from "@/entities/proposed-changes/ui/routing/proposed-change-urls";
import { useProposedChangeOutlet } from "@/entities/proposed-changes/ui/routing/use-proposed-change-outlet";
import { SchemaChangesTabContent } from "@/entities/schema-changes/ui/schema-changes-tab-content";

export function Component() {
  const { proposedChangeData, sourceBranch } = useProposedChangeOutlet();
  return (
    // A staged schema applies to its branch, not to the merge that the proposed change makes.
    <SchemaChangesTabContent
      branchName={sourceBranch}
      includeStaged={false}
      schemaDiffUrl={getProposedChangeDetailsUrl(proposedChangeData.id, "schema")}
    />
  );
}
