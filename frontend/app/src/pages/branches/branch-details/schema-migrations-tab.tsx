import { SchemaMigrationsTabContent } from "@/pages/schema-migrations/schema-migrations-tab-content";

import { useBranchDetailsOutlet } from "@/entities/branches/ui/routing/use-branch-details-outlet";

export function Component() {
  const { branch } = useBranchDetailsOutlet();
  return <SchemaMigrationsTabContent branchName={branch.name} />;
}
