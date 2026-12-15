import type { SchemaChangeSummary } from "@/entities/schema-changes/domain/model/schema-change";
import { getSchemaChanges } from "@/entities/schema-changes/domain/use-cases/get-schema-changes";

export interface GetAllSchemaChangesParams {
  branchName: string;
  /** How many schema changes each request reads. */
  pageSize: number;
}

/** Every applied schema change of the branch, newest first, read one page after the other. */
export async function getAllSchemaChanges({
  branchName,
  pageSize,
}: GetAllSchemaChangesParams): Promise<SchemaChangeSummary[]> {
  const changes: SchemaChangeSummary[] = [];
  for (;;) {
    const page = await getSchemaChanges({
      branchName,
      limit: pageSize,
      offset: changes.length,
      includeStaged: false,
    });
    changes.push(...page.items);
    // An empty page ends the read too, so a count that grows while it reads cannot keep it going.
    if (page.items.length === 0 || changes.length >= page.count) return changes;
  }
}
