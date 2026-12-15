import { getBranchDetailsUrl } from "@/entities/branches/ui/routing/branch-urls";
import { useBranchDetailsOutlet } from "@/entities/branches/ui/routing/use-branch-details-outlet";
import { SchemaChangesTabContent } from "@/entities/schema-changes/ui/schema-changes-tab-content";

export function Component() {
  const { branch } = useBranchDetailsOutlet();
  return (
    <SchemaChangesTabContent
      branchName={branch.name}
      schemaDiffUrl={getBranchDetailsUrl(branch.name, "schema")}
    />
  );
}
