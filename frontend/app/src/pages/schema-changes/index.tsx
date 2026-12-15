import { useTitle } from "@/shared/hooks/useTitle";

import { SchemaChangesPage } from "@/entities/schema-changes/ui/schema-changes-page";

export function Component() {
  useTitle("Schema migrations");

  return <SchemaChangesPage />;
}
