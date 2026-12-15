import { getProposedChangeDetailsUrl } from "@/entities/proposed-changes/ui/routing/proposed-change-urls";
import { useProposedChangeOutlet } from "@/entities/proposed-changes/ui/routing/use-proposed-change-outlet";
import { SchemaChangesTabContent } from "@/entities/schema-changes/ui/schema-changes-tab-content";

export function Component() {
  const { proposedChangeData, sourceBranch } = useProposedChangeOutlet();
  return (
    <SchemaChangesTabContent
      branchName={sourceBranch}
      schemaDiffUrl={getProposedChangeDetailsUrl(proposedChangeData.id, "schema")}
    />
  );
}
