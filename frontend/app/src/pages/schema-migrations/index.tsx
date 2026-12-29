import { SchemaMigrationsPage } from "@/pages/schema-migrations/schema-migrations-page";

import { useTitle } from "@/shared/hooks/useTitle";

export function Component() {
  useTitle("Schema Migrations");

  return <SchemaMigrationsPage />;
}
