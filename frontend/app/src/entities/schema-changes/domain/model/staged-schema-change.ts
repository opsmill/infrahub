import type {
  SchemaChangeApplicationStatus,
  SchemaChangeImpactStatus,
  SchemaChangeStepStatus,
} from "@/shared/api/graphql/generated/types";

import type { SchemaChangeMigration } from "@/entities/schema-changes/domain/model/schema-change";

/** Where a staged schema change stands, from what its impact and its last apply say. */
export const STAGED_STATES = [
  "APPLYING",
  "APPLY_FAILED",
  "NOT_CALCULATED",
  "CALCULATING",
  "IMPACT_FAILED",
  "INVALID",
  "OUT_OF_DATE",
  "WOULD_FAIL",
  "READY",
] as const;

export type StagedState = (typeof STAGED_STATES)[number];

/** An apply of the staged schema change, as the application that records it. */
export interface StagedApply {
  status: SchemaChangeApplicationStatus;
  at: string;
  /** When the apply last changed: its end, once it ended. */
  updated_at: string;
  error: string | null;
}

/** The parts of an impact that decide the state of its staged schema change. */
export interface StagedImpactState {
  status: SchemaChangeImpactStatus;
  calculated_at: string;
  out_of_date: boolean | null;
  schema_error: string | null;
  invalid_operations: unknown[];
  steps: { items: Array<{ status: SchemaChangeStepStatus }> };
}

export interface StagedStateInput {
  impact: StagedImpactState | null;
  /** The applies of the staged schema change, in the order they started. */
  applies: StagedApply[];
}

/** The staged schema change of a branch, as the banner of every page reads it. */
export interface StagedSchemaChange extends StagedStateInput {
  id: string;
  name: string;
}

/** The units of deletion, in the order the views name them. */
export const DELETED_UNITS = ["object", "value", "peer"] as const;

/** What a unit of deletion is: an object of a removed kind, a value of a removed attribute, or a peer of a removed relationship. */
export type DeletedUnit = (typeof DELETED_UNITS)[number];

export interface DataEffect {
  /** The nodes that the migrations would change: of each kind, those of the migration that changes the most. */
  changedNodes: number;
  isLowerBound: boolean;
  deleted: Record<DeletedUnit, number>;
}

/** Where the failing objects of a refused apply are: in the current impact, or no longer stored. */
export type ApplyAttemptFailingObjects = "CURRENT_IMPACT" | "NO_LONGER_STORED";

/** An apply of the staged schema change that ended without changing the branch. */
export interface ApplyAttempt {
  id: string;
  status: SchemaChangeApplicationStatus;
  at: string;
  /** The raw error that the apply stores. */
  error: string | null;
  /** The migrations that the apply did not apply: failed, cancelled or rolled back. */
  migrations: SchemaChangeMigration[];
  /** For a refused apply only. */
  failing_objects: ApplyAttemptFailingObjects | null;
}
