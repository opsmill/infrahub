import type {
  SchemaChangeImpactStatus,
  SchemaChangeMigrationCause,
  SchemaChangeStepDirection,
  SchemaChangeStepStatus,
} from "@/shared/api/graphql/generated/types";

import type {
  LeftOutOperation,
  Page,
  SchemaChangeMigration,
  SchemaChangeValidation,
} from "@/entities/schema-changes/domain/model/schema-change";

export interface CausedMigration {
  migration: SchemaChangeMigration;
  causes: { cause: SchemaChangeMigrationCause; position: number }[];
}

export interface BeforeMergeValidation extends SchemaChangeValidation {
  /** The order of the validation in its step, which selects it when the next failing objects load. */
  position: number;
}

/** What one schema change of the branch would run and check on the default branch if the merge ran now. */
export interface BeforeMergeStep {
  id: string;
  /** The order of the step in the result, which selects it when the next failing objects load. */
  position: number;
  direction: SchemaChangeStepDirection;
  status: SchemaChangeStepStatus;
  /** Why the merge would refuse the schema change, for a step in conflict. */
  error: string | null;
  /** The revision that the schema change would get on the default branch. */
  target_version: number | null;
  schema_change: { id: string; branch: string; version: number | null } | null;
  left_out_operations: LeftOutOperation[];
  migrations: Page<CausedMigration>;
  validations: Page<BeforeMergeValidation>;
}

/** What a merge of the branch into the default branch would do, as last checked. */
export interface BeforeMergeResult {
  id: string;
  status: SchemaChangeImpactStatus;
  /** When the check started reading the branch. */
  calculated_at: string;
  /** Whether the schema of either branch changed, or the branch was rebased, after the check; null while it runs or when it failed. */
  out_of_date: boolean | null;
  error: string | null;
  /** Why the merge as a whole would be refused; empty when it would not. */
  refusals: string[];
  steps: Page<BeforeMergeStep>;
}
