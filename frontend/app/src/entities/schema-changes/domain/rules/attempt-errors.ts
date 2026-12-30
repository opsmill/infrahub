import type { SchemaChangeMigration } from "@/entities/schema-changes/domain/model/schema-change";

const normalize = (error: string) => error.trim();

/**
 * The errors to show at one place, without those that a more specific place already shows, each
 * once and in their order: a migration is more specific than its step, and a step than its apply or merge.
 */
export function getUnrepeatedErrors(
  errors: Array<string | null>,
  moreSpecificErrors: Array<string | null>
): string[] {
  const shownElsewhere = new Set(
    moreSpecificErrors.flatMap((error) => (error ? [normalize(error)] : []))
  );
  const kept = new Map<string, string>();
  for (const error of errors) {
    if (!error) continue;
    const key = normalize(error);
    if (!shownElsewhere.has(key) && !kept.has(key)) kept.set(key, error);
  }
  return [...kept.values()];
}

export function getMigrationErrors(migrations: SchemaChangeMigration[]): string[] {
  return migrations.flatMap((migration) => migration.errors);
}
