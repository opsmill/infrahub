import type { BeforeMergeDataFailingNodesResponse } from "@/entities/schema-changes/api/get-before-merge-data-failing-nodes-from-api";
import type { BeforeMergeFailingNodesResponse } from "@/entities/schema-changes/api/get-before-merge-failing-nodes-from-api";
import type { BeforeMergeResultResponse } from "@/entities/schema-changes/api/get-before-merge-result-from-api";
import type { BeforeMergeStepsResponse } from "@/entities/schema-changes/api/get-before-merge-steps-from-api";

import { generateSchemaChangeMigration } from "./schema-change";

type ResultWire = NonNullable<BeforeMergeResultResponse["InfrahubSchemaChangeBeforeMergeResult"]>;
type StepWire = ResultWire["steps"]["edges"][number]["node"];
type ValidationWire = StepWire["validations"]["edges"][number]["node"];
type MigrationWire = StepWire["migrations"]["edges"][number]["node"];
type FailingNodeWire = ValidationWire["failing_nodes"]["edges"][number]["node"];

export const generateFailingNodeWires = (count: number, start = 1): FailingNodeWire[] =>
  Array.from({ length: count }, (_, index) => ({
    id: `device-id-${start + index}`,
    kind: "InfraDevice",
    display_label: `device-${String(start + index).padStart(2, "0")}`,
    detail: null,
  }));

export const generateBeforeMergeValidationWire = (
  overrides: Partial<ValidationWire> = {}
): ValidationWire => ({
  id: "before-merge-validation-1",
  position: 0,
  constraint_name: "attribute.optional.update",
  path: "schema/InfraDevice/serial/optional",
  result: "PASSED",
  error: null,
  causes: [{ position: 0 }],
  failing_nodes: { count: 0, hidden_count: 0, total: 0, edges: [] },
  ...overrides,
});

export const generateBeforeMergeMigrationWire = (
  overrides: Partial<MigrationWire> = {}
): MigrationWire => ({
  ...generateSchemaChangeMigration({
    id: "before-merge-migration-1",
    migration_name: "node.attribute.add",
    path: "schema/InfraDevice/role",
    schema_kind: "InfraDevice",
    field_name: "role",
    property_name: null,
    status: "PLANNED",
    kind_counts: [{ kind: "InfraDevice", node_count: 120, deleted_count: 0 }],
  }),
  kind_counts: [{ kind: "InfraDevice", node_count: 120, deleted_count: 0 }],
  causes: [{ cause: "STATED", position: 0 }],
  ...overrides,
});

export const generateBeforeMergeStepWire = (overrides: Partial<StepWire> = {}): StepWire => ({
  id: "before-merge-step-1",
  position: 0,
  direction: "BRANCH_ON_DEFAULT",
  status: "PASSES",
  error: null,
  summary: "Add serial to InfraDevice",
  target_version: 14,
  schema_change: { id: "change-2", branch: "add-serial", version: 2 },
  left_out_operations: [],
  migrations: { count: 0, edges: [] },
  validations: { count: 0, edges: [] },
  ...overrides,
});

/** A step whose validation of operation 0 would make objects of the default branch fail. */
export const generateWouldFailStepWire = (
  overrides: Partial<StepWire> = {},
  { total = 37, stored = 12 }: { total?: number; stored?: number } = {}
): StepWire =>
  generateBeforeMergeStepWire({
    status: "WOULD_FAIL",
    validations: {
      count: 1,
      edges: [
        {
          node: generateBeforeMergeValidationWire({
            result: "FAILED",
            failing_nodes: {
              total,
              count: stored,
              hidden_count: 0,
              edges: generateFailingNodeWires(Math.min(stored, 10)).map((node) => ({ node })),
            },
          }),
        },
      ],
    },
    ...overrides,
  });

export const generateBeforeMergeResultWire = (
  overrides: Partial<ResultWire> = {},
  steps: StepWire[] = [generateBeforeMergeStepWire()]
): ResultWire => ({
  id: "before-merge-1",
  status: "DONE",
  stage: null,
  calculated_at: "2026-12-15T09:00:00Z",
  out_of_date: false,
  error: null,
  task_id: "before-merge-task-1",
  refusals: [],
  steps: { count: steps.length, edges: steps.map((node) => ({ node })) },
  data_validations: { count: 0, edges: [] },
  ...overrides,
});

/** A step that runs a schema change of the default branch on the objects that came from the branch. */
export const generateMainOnBranchStepWire = (overrides: Partial<StepWire> = {}): StepWire =>
  generateBeforeMergeStepWire({
    id: "before-merge-main-step-1",
    direction: "DEFAULT_ON_BRANCH",
    summary: "Add role to InfraDevice",
    target_version: null,
    schema_change: { id: "main-change-7", branch: "main", version: 7 },
    migrations: { count: 1, edges: [{ node: generateBeforeMergeMigrationWire() }] },
    ...overrides,
  });

export const generateBeforeMergeDataFailingNodesApiResult = (
  nodes: FailingNodeWire[],
  count: number,
  resultId = "before-merge-1"
) => ({
  data: {
    InfrahubSchemaChangeBeforeMergeResult: {
      id: resultId,
      data_validations: {
        edges: [
          {
            node: {
              failing_nodes: {
                count,
                hidden_count: 0,
                total: count,
                edges: nodes.map((node) => ({ node })),
              },
            },
          },
        ],
      },
    },
  } satisfies BeforeMergeDataFailingNodesResponse,
});

export const generateBeforeMergeResultApiResult = (wire: ResultWire | null) => ({
  data: { InfrahubSchemaChangeBeforeMergeResult: wire } satisfies BeforeMergeResultResponse,
});

export const generateBeforeMergeFailingNodesApiResult = (
  nodes: FailingNodeWire[],
  count: number,
  resultId = "before-merge-1"
) => ({
  data: {
    InfrahubSchemaChangeBeforeMergeResult: {
      id: resultId,
      steps: {
        edges: [
          {
            node: {
              validations: {
                edges: [
                  {
                    node: {
                      failing_nodes: {
                        count,
                        hidden_count: 0,
                        total: count,
                        edges: nodes.map((node) => ({ node })),
                      },
                    },
                  },
                ],
              },
            },
          },
        ],
      },
    },
  } satisfies BeforeMergeFailingNodesResponse,
});

/** A page of the steps of a result, as the query of a later page of steps returns it. */
export const generateBeforeMergeStepsApiResult = (
  steps: StepWire[],
  count: number,
  resultId = "before-merge-1"
) => ({
  data: {
    InfrahubSchemaChangeBeforeMergeResult: {
      id: resultId,
      steps: { count, edges: steps.map((node) => ({ node })) },
    },
  } satisfies BeforeMergeStepsResponse,
});
