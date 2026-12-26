import type { StagedStateInput } from "@/entities/schema-changes/domain/model/staged-schema-change";
import { getStagedState } from "@/entities/schema-changes/domain/rules/staged-schema-change";

import { STAGED_SCHEMA_CHANGE_POLL_INTERVAL_MS } from "./schema-changes.constants";

const LONG_RUNNING_SCHEMA_WORK_MS = 30 * 60_000;
const LONG_RUNNING_POLL_INTERVAL_MS = 30_000;

export function getSchemaChangePollInterval(updatedAt: string | undefined) {
  return updatedAt && Date.now() - Date.parse(updatedAt) >= LONG_RUNNING_SCHEMA_WORK_MS
    ? LONG_RUNNING_POLL_INTERVAL_MS
    : STAGED_SCHEMA_CHANGE_POLL_INTERVAL_MS;
}

export function getStagedWorkPollInterval(staged: StagedStateInput | null | undefined) {
  if (!staged) return false;
  switch (getStagedState(staged)) {
    case "APPLYING":
      return getSchemaChangePollInterval(staged.applies.at(-1)?.updated_at);
    case "CALCULATING":
      return getSchemaChangePollInterval(staged.impact?.calculated_at);
    default:
      return false;
  }
}
