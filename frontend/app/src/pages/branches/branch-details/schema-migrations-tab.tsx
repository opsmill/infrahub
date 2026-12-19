import { useBranchDetailsOutlet } from "@/entities/branches/ui/routing/use-branch-details-outlet";
import { SchemaMigrationsTabContent } from "@/entities/schema-changes/ui/schema-migrations-tab-content";

export function Component() {
  const { branch } = useBranchDetailsOutlet();
  return <SchemaMigrationsTabContent branchName={branch.name} />;
}
