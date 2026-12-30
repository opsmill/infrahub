import { useTitle } from "@/shared/hooks/useTitle";

import { StagedSchemaPage } from "@/entities/schema-changes/ui/staged-schema-page";

export function Component() {
  useTitle("Staged schema");

  return <StagedSchemaPage />;
}
