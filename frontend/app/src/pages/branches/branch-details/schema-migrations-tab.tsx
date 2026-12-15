import { getBranchDetailsUrl } from "@/entities/branches/ui/routing/branch-urls";
import { useBranchDetailsOutlet } from "@/entities/branches/ui/routing/use-branch-details-outlet";
import { SchemaMigrationsTabContent } from "@/entities/schema-changes/ui/schema-migrations-tab-content";

export function Component() {
  const { branch } = useBranchDetailsOutlet();
  return (
    <SchemaMigrationsTabContent
      branchName={branch.name}
      schemaDiffUrl={getBranchDetailsUrl(branch.name, "schema")}
    />
  );
}
