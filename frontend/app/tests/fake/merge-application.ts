import type { MergeApplicationResponse } from "@/entities/schema-changes/api/get-merge-application-from-api";

import { generateSchemaChangeMigration } from "./schema-change";

type ApplicationWire = NonNullable<
  MergeApplicationResponse["InfrahubSchemaChangeMergeApplication"]
>;
type StepWire = ApplicationWire["steps"]["edges"][number]["node"];
type ValidationWire = ApplicationWire["final_validations"]["edges"][number]["node"];

export const generateMergeStepWire = (overrides: Partial<StepWire> = {}): StepWire => ({
  id: "merge-step-1",
  direction: "BRANCH_ON_DEFAULT",
  status: "NOT_REACHED",
  error: null,
  summary: "testingdevice_serial_update",
  schema_change: { id: "change-1", branch: "asset-tag-unique", version: 1 },
  left_out_operations: [],
  migrations: { count: 0, edges: [] },
  ...overrides,
});

export const generateFinalValidationWire = (
  overrides: Partial<ValidationWire> = {}
): ValidationWire => ({
  id: "final-validation-1",
  constraint_name: "node.attribute.add",
  path: "schema/TestingDevice/asset_tag",
  result: "PASSED",
  error: null,
  causes: [],
  failing_nodes: { count: 0, hidden_count: 0, total: 0, edges: [] },
  ...overrides,
});

export const generateMergeApplicationWire = (
  overrides: Partial<ApplicationWire> = {},
  steps: StepWire[] = [generateMergeStepWire()],
  finalValidations: ValidationWire[] = []
): ApplicationWire => ({
  id: "merge-1",
  status: "REFUSED",
  branch: "main",
  source_branch: "asset-tag-unique",
  at: "2026-12-15T12:31:11Z",
  updated_at: "2026-12-15T12:31:45Z",
  error: null,
  steps: { count: steps.length, edges: steps.map((node) => ({ node })) },
  final_validations: {
    count: finalValidations.length,
    edges: finalValidations.map((node) => ({ node })),
  },
  ...overrides,
});

/** A merge that a validation refused before it wrote anything: its error counts the objects, none is stored. */
export const REFUSED_BEFORE_FIRST_WRITE = generateMergeApplicationWire({
  status: "REFUSED",
  source_branch: "serial-required",
  error:
    "Schema revision 'testingdevice_serial_update' (version 2): The validation attribute.optional.update of the attribute 'serial' of 'TestingDevice' failed for 1 object. Cause: the change of 'optional' on the attribute 'serial' of 'TestingDevice'.\nFix the objects that fail these validations, and merge again.",
});

/** A merge that the final check rolled back, with the objects that failed it. */
export const ROLLED_BACK_IN_FINAL_CHECK = generateMergeApplicationWire(
  {
    status: "ROLLED_BACK",
    error:
      "Failed to merge branch 'asset-tag-unique': the final check failed. The validation node.uniqueness_constraints.update of the kind 'TestingDevice' failed for 3 objects. The merge was rolled back and the default branch is unchanged. Fix the cause and merge again.",
  },
  [
    generateMergeStepWire({ status: "ROLLED_BACK", summary: "testingdevice_asset_tag_add" }),
    generateMergeStepWire({
      id: "merge-step-2",
      status: "ROLLED_BACK",
      summary: "testingdevice_asset_tag_update",
      schema_change: { id: "change-2", branch: "asset-tag-unique", version: 2 },
    }),
  ],
  [
    generateFinalValidationWire(),
    generateFinalValidationWire({
      id: "final-validation-2",
      constraint_name: "node.uniqueness_constraints.update",
      path: "schema/TestingDevice/uniqueness_constraints",
      result: "FAILED",
      failing_nodes: {
        total: 3,
        count: 3,
        hidden_count: 0,
        edges: [1, 2, 3].map((index) => ({
          node: {
            id: `device-${index}`,
            kind: "TestingDevice",
            display_label: null,
            detail: "asset_tag.value='unassigned'",
          },
        })),
      },
    }),
  ]
);

const MIGRATION_ERROR = "The location of the devices could not be added";
const ROLLED_BACK_IN_MIGRATION_ERROR =
  "Failed to merge branch 'add-location': the schema revision 'testingdevice_location_add' (version 2) failed in the migration node.attribute.add on schema/TestingDevice/location. The merge was rolled back and the default branch is unchanged. Fix the cause and merge again.";

/** A merge that a failed migration rolled back: the step repeats the merge's error, the migration holds its own. */
export const ROLLED_BACK_IN_MIGRATION = generateMergeApplicationWire(
  { status: "ROLLED_BACK", error: ROLLED_BACK_IN_MIGRATION_ERROR, source_branch: "add-location" },
  [
    generateMergeStepWire({
      id: "merge-step-1",
      status: "ROLLED_BACK",
      summary: "testingdevice_serial_update",
      schema_change: { id: "change-1", branch: "add-location", version: 1 },
    }),
    generateMergeStepWire({
      id: "merge-step-2",
      status: "FAILED",
      error: ROLLED_BACK_IN_MIGRATION_ERROR,
      summary: "testingdevice_location_add",
      schema_change: { id: "change-2", branch: "add-location", version: 2 },
      migrations: {
        count: 1,
        edges: [
          {
            node: {
              ...generateSchemaChangeMigration({
                id: "merge-migration-1",
                migration_name: "node.attribute.add",
                path: "schema/TestingDevice/location",
                schema_kind: "TestingDevice",
                field_name: "location",
                property_name: null,
                status: "FAILED",
                errors: [MIGRATION_ERROR],
              }),
              kind_counts: null,
              kind_counts_unknown_reason: null,
            },
          },
        ],
      },
    }),
    generateMergeStepWire({
      id: "merge-step-3",
      summary: "testingdevice_role_add",
      schema_change: { id: "change-3", branch: "add-location", version: 3 },
    }),
  ]
);

export const generateMergeApplicationApiResult = (wire: ApplicationWire | null) => ({
  data: { InfrahubSchemaChangeMergeApplication: wire } satisfies MergeApplicationResponse,
});
