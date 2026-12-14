import type {
  SchemaChangeApplicationStatus,
  SchemaChangeApplicationType,
  SchemaChangeLeftOutReason,
  SchemaChangeMigrationCause,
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

export interface SchemaChangeParent {
  id: string;
  name: string;
  version: number;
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

export interface SchemaChangeOperationWithMigrationCount extends SchemaChangeOperation {
  migration_count: number;
  /** Whether a migration of the first page that the list read for the operation failed. */
  has_failed_migration: boolean;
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

export interface SchemaChangeDetail extends SchemaChangeSummary {
  branch: string;
  parent: SchemaChangeParent | null;
  steps: Page<SchemaChangeStep>;
}

/** A schema change read at its place in the branch's history, newest first, which later reads of its parts reuse. */
export interface Located<TValue> {
  offset: number;
  value: TValue;
}
