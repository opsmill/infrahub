import type {
  SchemaChangeApplicationStatus,
  SchemaChangeApplicationType,
  SchemaChangeImpactStatus,
  SchemaChangeInvalidOperationReason,
  SchemaChangeLeftOutReason,
  SchemaChangeMigrationCause,
  SchemaChangeMigrationCountUnknownReason,
  SchemaChangeMigrationStatus,
  SchemaChangeSource,
  SchemaChangeStatus,
  SchemaChangeStepDirection,
  SchemaChangeStepStatus,
  SchemaChangeValidationResult,
  SchemaOperationNodeType,
  SchemaOperationSection,
  SchemaOperationType,
} from "@/shared/api/graphql/generated/types";

export type JsonValue =
  | string
  | number
  | boolean
  | null
  | JsonValue[]
  | { [key: string]: JsonValue };

export interface Page<TItem> {
  count: number;
  items: TItem[];
}

export interface SchemaChangeSummary {
  id: string;
  name: string;
  summary: string;
  source: SchemaChangeSource;
  status: SchemaChangeStatus;
  version: number | null;
  applied_at: string | null;
  created_at: string;
  operation_count: number;
  first_operation: SchemaChangeOperation | null;
}

/** A page of the history; the first page also carries the staged schema change of the branch, if any. */
export interface SchemaChangeHistoryPage extends Page<SchemaChangeSummary> {
  staged: SchemaChangeSummary | null;
}

export interface SchemaChangeParent {
  id: string;
  name: string;
  branch: string;
  version: number;
}

export interface MigrationKindCount {
  kind: string;
  /** The nodes of this kind that the migration would change. */
  node_count: number;
  /** The nodes, attribute values or peers that the migration would delete on these nodes. */
  deleted_count: number;
}

export interface SchemaChangeMigration {
  id: string;
  migration_name: string;
  path: string;
  schema_kind: string;
  field_name: string | null;
  property_name: string | null;
  status: SchemaChangeMigrationStatus;
  errors: string[];
  /** For a planned migration, what it would change on each kind; null when the impact could not count it. */
  kind_counts: MigrationKindCount[] | null;
  kind_counts_unknown_reason: SchemaChangeMigrationCountUnknownReason | null;
}

export interface OperationMigration {
  cause: SchemaChangeMigrationCause;
  migration: SchemaChangeMigration;
}

export interface SchemaChangeOperation {
  position: number;
  operation_type: SchemaOperationType;
  kind: string;
  node_type: SchemaOperationNodeType | null;
  section: SchemaOperationSection | null;
  element_name: string | null;
  property_name: string | null;
  previous_value: JsonValue;
  value: JsonValue;
}

export type MigrationCounts = Pick<SchemaChangeMigration, "migration_name" | "kind_counts">;

export interface SchemaChangeOperationWithMigrationCount extends SchemaChangeOperation {
  migration_count: number;
  /** Whether a recorded migration of this operation failed. */
  has_failed_migration: boolean;
  /** Data counts of the migrations planned by the current impact. */
  planned_migration_counts: MigrationCounts[];
}

export interface FailingNode {
  id: string;
  kind: string | null;
  display_label: string | null;
  detail: string | null;
}

export interface FailingNodes extends Page<FailingNode> {
  hidden_count: number;
  total: number;
}

export interface SchemaChangeValidation {
  id: string;
  constraint_name: string;
  path: string;
  result: SchemaChangeValidationResult;
  error: string | null;
  failing_nodes: FailingNodes;
  /** The positions of the operations that caused the validation; empty when no cause is recorded. */
  cause_positions: number[];
}

export interface LeftOutOperation {
  reason: SchemaChangeLeftOutReason;
  operation: SchemaChangeOperation;
}

export interface SchemaChangeApplication {
  id: string;
  type: SchemaChangeApplicationType;
  status: SchemaChangeApplicationStatus;
  branch: string;
  source_branch: string | null;
  at: string;
  /** The last time the application changed: when it ended, once it has. */
  updated_at: string;
  error: string | null;
  final_validations: Page<SchemaChangeValidation>;
}

export interface SchemaChangeStep {
  id: string;
  direction: SchemaChangeStepDirection;
  status: SchemaChangeStepStatus;
  at: string | null;
  error: string | null;
  application: SchemaChangeApplication;
  left_out_operations: LeftOutOperation[];
  migrations: Page<SchemaChangeMigration>;
  validations: Page<SchemaChangeValidation>;
}

export interface InvalidOperation {
  position: number;
  reason: SchemaChangeInvalidOperationReason;
  /** The value on the branch for VALUE_CHANGED, the definition of the element for ELEMENT_EXISTS, null for ELEMENT_REMOVED. */
  current_value: JsonValue;
}

/** One schema change inside an impact: what it would run and check, calculated without applying it. */
export interface ImpactStep {
  id: string;
  status: SchemaChangeStepStatus;
  error: string | null;
  migrations: Page<SchemaChangeMigration>;
  validations: Page<SchemaChangeValidation>;
}

/** The calculation that a staged impact and a check of a merge share. */
export interface ImpactCalculation {
  id: string;
  status: SchemaChangeImpactStatus;
  /** When the calculation started reading the branch. */
  calculated_at: string;
  /** What a running calculation is doing, such as "Updating the diff of the branch"; null once it ended. */
  stage: string | null;
  /** Whether a change after the calculation makes it out of date; null while it runs or when it failed. */
  out_of_date: boolean | null;
  error: string | null;
  /** The task that runs the calculation, whose log holds the details of a failed one; null when none is known. */
  task_id: string | null;
}

/** What a staged schema change would do to the data of its branch, calculated without applying it. */
export interface SchemaChangeImpact extends ImpactCalculation {
  /** Whether nodes of the kinds that the impact reads changed after it was calculated; null when not known. */
  data_changed: boolean | null;
  schema_error: string | null;
  invalid_operations: InvalidOperation[];
  steps: Page<ImpactStep>;
}

export interface SchemaChangeDetail extends SchemaChangeSummary {
  branch: string;
  parent: SchemaChangeParent | null;
  steps: Page<SchemaChangeStep>;
  /** The version that an apply would give a staged schema change now; null for any other status. */
  expected_version: number | null;
  impact: SchemaChangeImpact | null;
}

/**
 * Which schema changes a view lists: every schema change of the branch with its staged one first,
 * or only those that a merge of the branch applies to the default branch, as a proposed change does.
 */
export type SchemaChangeHistoryScope = "BRANCH" | "MERGE";
