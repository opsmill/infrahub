import type {
  SchemaChangeApplicationStatus,
  SchemaChangeStepDirection,
  SchemaChangeStepStatus,
} from "@/shared/api/graphql/generated/types";

import type {
  LeftOutOperation,
  Page,
  SchemaChangeMigration,
  SchemaChangeValidation,
} from "@/entities/schema-changes/domain/model/schema-change";

/** One schema change that a merge applied, or tried to apply, on the default branch. */
export interface MergeApplicationStep {
  id: string;
  direction: SchemaChangeStepDirection;
  status: SchemaChangeStepStatus;
  /** For a failed step of a merge, the error repeats the error of the merge. */
  error: string | null;
  summary: string;
  /** After a successful merge, the copy of the schema change on the default branch. */
  schema_change: { id: string; branch: string; version: number | null } | null;
  /** The operations of the schema change that the merge did not apply, with the reason. */
  left_out_operations: LeftOutOperation[];
  migrations: Page<SchemaChangeMigration>;
}

/** The last merge of a branch into the default branch: running, refused, failed, rolled back or applied. */
export interface MergeApplication {
  id: string;
  status: SchemaChangeApplicationStatus;
  /** The default branch, which the merge changes. */
  branch: string;
  /** The branch that the merge merges. */
  source_branch: string | null;
  at: string;
  /** The last time the merge changed: when it ended, once it has. */
  updated_at: string;
  error: string | null;
  steps: Page<MergeApplicationStep>;
  /** The validations that the merge runs once after its last step; empty when it did not reach it. */
  final_validations: Page<SchemaChangeValidation>;
}
