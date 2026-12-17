import { BranchDetails } from "@/entities/branches/ui/branch-details";
import { useBranchDetailsOutlet } from "@/entities/branches/ui/routing/use-branch-details-outlet";
import { BranchSchemaSummary } from "@/entities/schema-changes/ui/branch-schema-summary";

export function Component() {
  const { branch } = useBranchDetailsOutlet();
  return (
    <BranchDetails
      branchName={branch.name}
      schemaRow={<BranchSchemaSummary branchName={branch.name} />}
    />
  );
}
