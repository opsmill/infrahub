import type { BranchContextParams } from "@/shared/api/types";

import type { Located } from "@/entities/schema-changes/domain/model/schema-change";
import { SchemaChangeNotFoundError } from "@/entities/schema-changes/domain/model/schema-change-not-found-error";
import { getSchemaChanges } from "@/entities/schema-changes/domain/use-cases/get-schema-changes";

export interface SchemaChangeLocationParams extends BranchContextParams {
  schemaChangeId: string;
  /** Where the schema change was in the branch's history, newest first, when the caller last read it. */
  offsetHint: number;
  /** How many schema changes each request reads while searching the history for the schema change. */
  lookupLimit: number;
}

/**
 * Reads the schema change at an offset. `readValue` runs only once the ID matches, so its checks
 * of the response never run against another schema change.
 */
export type SchemaChangeReader<TValue> = (
  offset: number
) => Promise<{ schemaChangeId: string; readValue: () => TValue } | null>;

async function findSchemaChangeOffset({
  branchName,
  schemaChangeId,
  lookupLimit,
}: Omit<SchemaChangeLocationParams, "offsetHint">): Promise<number | null> {
  for (let offset = 0; ; offset += lookupLimit) {
    const page = await getSchemaChanges({ branchName, limit: lookupLimit, offset });
    const index = page.items.findIndex((change) => change.id === schemaChangeId);
    if (index >= 0) return offset + index;
    if (offset + lookupLimit >= page.count) return null;
  }
}

/**
 * Reads part of a schema change at the offset where the caller last saw it, and searches the
 * branch's history when newer schema changes moved it, because the API reads schema changes by offset only.
 * Throws SchemaChangeNotFoundError when the branch has no schema change with this ID.
 */
export async function readSchemaChangeAt<TValue>(
  { offsetHint, ...location }: SchemaChangeLocationParams,
  read: SchemaChangeReader<TValue>
): Promise<Located<TValue>> {
  const atHint = await read(offsetHint);
  if (atHint?.schemaChangeId === location.schemaChangeId) {
    return { offset: offsetHint, value: atHint.readValue() };
  }

  const offset = await findSchemaChangeOffset(location);
  const atOffset = offset === null ? null : await read(offset);
  if (offset === null || atOffset?.schemaChangeId !== location.schemaChangeId) {
    throw new SchemaChangeNotFoundError(location);
  }
  return { offset, value: atOffset.readValue() };
}
