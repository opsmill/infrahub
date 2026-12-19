import { useTitle } from "@/shared/hooks/useTitle";

import { SchemaMigrationsPage } from "@/entities/schema-changes/ui/schema-migrations-page";

export function Component() {
  useTitle("Schema migrations");

  return <SchemaMigrationsPage />;
}
