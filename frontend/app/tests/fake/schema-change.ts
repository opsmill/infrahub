import type { SchemaChangeResponse } from "@/entities/schema-changes/api/get-schema-change-from-api";
import type { SchemaChangeOperationMigrationsResponse } from "@/entities/schema-changes/api/get-schema-change-operation-migrations-from-api";
import type { SchemaChangeOperationsResponse } from "@/entities/schema-changes/api/get-schema-change-operations-from-api";
import type { SchemaChangeStepMigrationsResponse } from "@/entities/schema-changes/api/get-schema-change-step-migrations-from-api";
import type { SchemaChangesResponse } from "@/entities/schema-changes/api/get-schema-changes-from-api";
import type {
  SchemaChangeMigration,
  SchemaChangeOperation,
} from "@/entities/schema-changes/domain/model/schema-change";

type SummaryWire = SchemaChangesResponse["InfrahubSchemaChange"]["edges"][number]["node"];
type DetailWire = SchemaChangeResponse["InfrahubSchemaChange"]["edges"][number]["node"];
type StepWire = DetailWire["steps"]["edges"][number]["node"];
type ImpactWire = NonNullable<DetailWire["impact"]>;
type ImpactStepWire = ImpactWire["steps"]["edges"][number]["node"];
type ValidationWire = ImpactStepWire["validations"]["edges"][number]["node"];
type ApplicationStepWire = StepWire & { application: NonNullable<StepWire["application"]> };
type OperationWire =
  SchemaChangeOperationsResponse["InfrahubSchemaChange"]["edges"][number]["node"]["operations"]["edges"][number]["node"];
type OperationMigrationEdgeWire =
  SchemaChangeOperationMigrationsResponse["InfrahubSchemaChange"]["edges"][number]["node"]["operations"]["edges"][number]["node"]["migrations"]["edges"][number];

export const generateSchemaChangeOperation = (
  overrides: Partial<SchemaChangeOperation> = {}
): SchemaChangeOperation => ({
  position: 0,
  operation_type: "ELEMENT_PROPERTY",
  kind: "LocationSite",
  node_type: null,
  section: "ATTRIBUTES",
  element_name: "shortname",
  property_name: "optional",
  previous_value: true,
  value: false,
  ...overrides,
});

export const generateSchemaChangeMigration = (
  overrides: Partial<SchemaChangeMigration> = {}
): SchemaChangeMigration => ({
  id: "migration-1",
  migration_name: "attribute.optional.update",
  path: "schema/LocationSite/shortname/optional",
  schema_kind: "LocationSite",
  field_name: "shortname",
  property_name: "optional",
  status: "APPLIED",
  errors: [],
  kind_counts: [],
  kind_counts_unknown_reason: null,
  ...overrides,
});

export const generateSummaryWire = (overrides: Partial<SummaryWire> = {}): SummaryWire => ({
  id: "change-1",
  name: "00002_locationsite_shortname_update",
  summary: "locationsite_shortname_update",
  source: "USER",
  status: "APPLIED",
  version: 2,
  applied_at: "2026-12-01T10:00:00Z",
  created_at: "2026-12-01T09:59:00Z",
  operations: { count: 1, edges: [{ node: generateSchemaChangeOperation() }] },
  ...overrides,
});

export const generateSchemaChangesApiResult = (
  nodes: SummaryWire[],
  count = nodes.length,
  revisionCount = count - nodes.filter((node) => node.status !== "APPLIED").length
) => ({
  data: {
    revisions: { count: revisionCount },
    InfrahubSchemaChange: { count, edges: nodes.map((node) => ({ node })) },
  } satisfies SchemaChangesResponse,
});

export const generateStepWire = (
  overrides: Partial<ApplicationStepWire> = {}
): ApplicationStepWire => ({
  id: "step-1",
  direction: "DIRECT",
  status: "APPLIED",
  at: "2026-12-01T10:00:00Z",
  error: null,
  application: {
    id: "application-1",
    type: "LOAD",
    status: "APPLIED",
    branch: "main",
    source_branch: null,
    at: "2026-12-01T10:00:00Z",
    updated_at: "2026-12-01T10:00:00Z",
    error: null,
    final_validations: { count: 0, edges: [] },
  },
  left_out_operations: [],
  migrations: { count: 0, edges: [] },
  validations: { count: 0, edges: [] },
  ...overrides,
});

export const generateValidationWire = (
  overrides: Partial<ValidationWire> = {}
): ValidationWire => ({
  id: "validation-1",
  constraint_name: "attribute.optional.update",
  path: "schema/LocationSite/shortname/optional",
  result: "PASSED",
  error: null,
  causes: [],
  failing_nodes: { count: 0, hidden_count: 0, total: 0, edges: [] },
  ...overrides,
});

export const generateImpactStepWire = (
  overrides: Partial<ImpactStepWire> = {}
): ImpactStepWire => ({
  id: "impact-step-1",
  status: "PASSES",
  error: null,
  migrations: { count: 0, edges: [] },
  validations: { count: 0, edges: [] },
  ...overrides,
});

export const generateImpactWire = (overrides: Partial<ImpactWire> = {}): ImpactWire => ({
  id: "impact-1",
  status: "DONE",
  stage: null,
  calculated_at: "2026-12-15T09:00:00Z",
  data_changed: false,
  out_of_date: false,
  error: null,
  task_id: "task-1",
  schema_error: null,
  invalid_operations: [],
  steps: { count: 1, edges: [{ node: generateImpactStepWire() }] },
  ...overrides,
});

export const generateDetailWire = (overrides: Partial<DetailWire> = {}): DetailWire => ({
  ...generateSummaryWire(),
  branch: "main",
  parent: null,
  expected_version: null,
  impact: null,
  steps: { count: 1, edges: [{ node: generateStepWire() }] },
  ...overrides,
});

export const generateSchemaChangeApiResult = (node: DetailWire | null) => ({
  data: {
    InfrahubSchemaChange: { edges: node ? [{ node }] : [] },
  } satisfies SchemaChangeResponse,
});

export const generateOperationWire = (
  overrides: Partial<OperationWire> = {},
  migrationCount = 0,
  migrationStatuses: OperationWire["migrations"]["edges"][number]["node"]["status"][] = []
): OperationWire => ({
  ...generateSchemaChangeOperation(),
  migrations: {
    count: migrationCount,
    edges: migrationStatuses.map((status) => ({
      node: { status, migration_name: "attribute.optional.update", kind_counts: [] },
    })),
  },
  ...overrides,
});

export const generateOperationsApiResult = (
  schemaChangeId: string,
  operations: OperationWire[],
  count = operations.length
) => ({
  data: {
    InfrahubSchemaChange: {
      edges: [
        {
          node: {
            id: schemaChangeId,
            operations: { count, edges: operations.map((node) => ({ node })) },
          },
        },
      ],
    },
  } satisfies SchemaChangeOperationsResponse,
});

export const generateOperationMigrationEdge = (
  migration: Partial<SchemaChangeMigration> = {},
  cause: OperationMigrationEdgeWire["cause"] = "STATED"
): OperationMigrationEdgeWire => ({ cause, node: generateSchemaChangeMigration(migration) });

export const generateOperationMigrationsApiResult = (
  schemaChangeId: string,
  position: number,
  edges: OperationMigrationEdgeWire[],
  count = edges.length
) => ({
  data: {
    InfrahubSchemaChange: {
      edges: [
        {
          node: {
            id: schemaChangeId,
            operations: { edges: [{ node: { position, migrations: { count, edges } } }] },
          },
        },
      ],
    },
  } satisfies SchemaChangeOperationMigrationsResponse,
});

export const generateStepMigrationsApiResult = (
  schemaChangeId: string,
  stepId: string,
  migrations: SchemaChangeMigration[],
  count = migrations.length
) => ({
  data: {
    InfrahubSchemaChange: {
      edges: [
        {
          node: {
            id: schemaChangeId,
            steps: {
              edges: [
                {
                  node: {
                    id: stepId,
                    migrations: { count, edges: migrations.map((node) => ({ node })) },
                  },
                },
              ],
            },
          },
        },
      ],
    },
  } satisfies SchemaChangeStepMigrationsResponse,
});

const APPLY_REFUSED_ERROR =
  "The validation attribute.optional.update of the attribute 'city' of 'LocationSite' failed for 3 objects. Cause: the change of 'optional' on the attribute 'city' of 'LocationSite'.\nFix the objects that fail these validations, and apply again.";
const APPLY_FAILED_ERROR = "Pool LocationRack.slot_number has no free number left for 4 objects";

/** A staged schema change whose last apply a validation refused, and whose impact is the one that refused it. */
export const generateApplyRefusedWire = (): DetailWire =>
  generateDetailWire({
    status: "STAGED",
    version: null,
    branch: "branch-1",
    impact: generateImpactWire({
      calculated_at: "2026-12-15T14:18:51Z",
      steps: {
        count: 1,
        edges: [
          {
            node: generateImpactStepWire({
              status: "WOULD_FAIL",
              validations: {
                count: 1,
                edges: [
                  {
                    node: generateValidationWire({
                      constraint_name: "attribute.optional.update",
                      path: "schema/LocationSite/city/optional",
                      result: "FAILED",
                      failing_nodes: {
                        count: 3,
                        hidden_count: 0,
                        total: 3,
                        edges: [1, 2, 3].map((index) => ({
                          node: {
                            id: `site-${index}`,
                            kind: "LocationSite",
                            display_label: `site-${index}`,
                            detail: null,
                          },
                        })),
                      },
                    }),
                  },
                ],
              },
            }),
          },
        ],
      },
    }),
    steps: {
      count: 1,
      edges: [
        {
          node: generateStepWire({
            id: "apply-step-1",
            status: "NOT_REACHED",
            application: {
              ...generateStepWire().application,
              type: "APPLY",
              status: "REFUSED",
              branch: "branch-1",
              at: "2026-12-15T14:18:50Z",
              updated_at: "2026-12-15T14:18:54Z",
              error: APPLY_REFUSED_ERROR,
            },
          }),
        },
      ],
    },
  });

/** A staged schema change whose last apply failed in a migration, after an earlier apply was refused. */
export const generateApplyFailedWire = (): DetailWire =>
  generateDetailWire({
    status: "STAGED",
    version: null,
    branch: "branch-1",
    impact: generateImpactWire({ calculated_at: "2026-12-15T14:16:47Z" }),
    steps: {
      count: 2,
      edges: [
        {
          node: generateStepWire({
            id: "apply-step-1",
            status: "NOT_REACHED",
            application: {
              ...generateStepWire().application,
              type: "APPLY",
              status: "REFUSED",
              branch: "branch-1",
              at: "2026-12-15T13:30:00Z",
              updated_at: "2026-12-15T13:30:03Z",
              error: APPLY_REFUSED_ERROR,
            },
          }),
        },
        {
          node: generateStepWire({
            id: "apply-step-2",
            status: "FAILED",
            error: APPLY_FAILED_ERROR,
            application: {
              ...generateStepWire().application,
              type: "APPLY",
              status: "FAILED",
              branch: "branch-1",
              at: "2026-12-15T14:16:46Z",
              updated_at: "2026-12-15T14:18:30Z",
              error: APPLY_FAILED_ERROR,
            },
            migrations: {
              count: 2,
              edges: [
                {
                  node: generateSchemaChangeMigration({
                    id: "apply-migration-1",
                    migration_name: "node.attribute.add",
                    path: "schema/LocationRack/slot_number",
                    status: "FAILED",
                    errors: [APPLY_FAILED_ERROR],
                  }),
                },
                {
                  node: generateSchemaChangeMigration({
                    id: "apply-migration-2",
                    migration_name: "node.attribute.add",
                    path: "schema/LocationSite/badge_policy",
                    status: "ROLLED_BACK",
                  }),
                },
              ],
            },
          }),
        },
      ],
    },
  });
