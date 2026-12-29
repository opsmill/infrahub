import type {
  SchemaChangeMigrationCause,
  SchemaChangeStepDirection,
  SchemaChangeStepStatus,
} from "@/shared/api/graphql/generated/types";

import type {
  ImpactCalculation,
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
  /** The order of the validation in its step or among the data validations, which selects it when the next failing objects load. */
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
  /** The summary of the schema change, kept when the schema change is deleted. */
  summary: string;
  /** The revision that the schema change would get on the default branch. */
  target_version: number | null;
  schema_change: { id: string; branch: string; version: number | null } | null;
  left_out_operations: LeftOutOperation[];
  migrations: Page<CausedMigration>;
  validations: Page<BeforeMergeValidation>;
}

/** What a merge of the branch into the default branch would do, as last checked. */
export interface BeforeMergeResult extends ImpactCalculation {
  data_changed: boolean | null;
  /** Why the merge as a whole would be refused; empty when it would not. */
  refusals: Array<{ kind: "STAGED_SCHEMA" } | { kind: "OTHER"; message: string }>;
  steps: Page<BeforeMergeStep>;
  /** The constraints that the data changes of the branch raise, which belong to no schema change. */
  data_validations: Page<BeforeMergeValidation>;
}
