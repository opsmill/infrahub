import { useAppHref } from "@/entities/navigation/ui/routing/use-app-href";

export const SCHEMA_MIGRATIONS_PATH = "/schema-migrations";
export const STAGED_SCHEMA_PATH = "/staged-schema";
export const SCHEMA_CHANGE_URL_KEY = "schema_change";

export function useSchemaMigrationUrls() {
  const href = useAppHref();
  return {
    details: (id: string, branch: string | null) =>
      href(SCHEMA_MIGRATIONS_PATH, { branch, query: { [SCHEMA_CHANGE_URL_KEY]: id } }),
    staged: (branch: string | null) => href(STAGED_SCHEMA_PATH, { branch }),
  };
}
