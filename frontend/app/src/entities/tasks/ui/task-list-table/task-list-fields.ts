import type { ColumnCandidate } from "@/entities/nodes/columns/domain/rules/get-column-candidates";
import type { FilterDefinition } from "@/entities/nodes/object/domain/model/filter-definition";
import { getFilterDefinitionName } from "@/entities/nodes/object/domain/rules/filter-definition";
import {
  FILTER_CONDITION,
  type FilterCondition,
} from "@/entities/nodes/object/ui/filters/filter-condition-select";
import { ATTRIBUTE_KIND } from "@/entities/schema/domain/model/attribute-kind";
import type { AttributeSchema } from "@/entities/schema/domain/model/schema";
import { DETAILS_SECTION_NAME } from "@/entities/schema/domain/model/section";
import {
  EXPECTED_START_FIELD,
  TASK_STATES,
  WORKFLOW_FIELD,
  WORKFLOW_TYPE_FIELD,
  WORKFLOW_TYPE_FILTER_ALL,
  WORKFLOW_TYPE_LABELS,
  WORKFLOW_TYPES,
} from "@/entities/tasks/domain/model/task";

type Choice = NonNullable<AttributeSchema["choices"]>[number];

function buildFieldSchema(name: string, label: string, choices?: Choice[]): AttributeSchema {
  return {
    name,
    label,
    kind: choices ? ATTRIBUTE_KIND.DROPDOWN : ATTRIBUTE_KIND.TEXT,
    choices,
    read_only: true,
    unique: false,
    optional: true,
    ordered: true,
    inherited: false,
    state: "present",
    allow_override: "none",
    display: "default",
    section: DETAILS_SECTION_NAME,
  };
}

/** The task fields shown as columns; the request filters on `<name>__value` for each one it accepts. */
export function getTaskFieldSchemas(branchNames: string[]) {
  return {
    branch: buildFieldSchema(
      "branch",
      "Branch",
      branchNames.map((name) => ({ name, label: name }))
    ),
    state: buildFieldSchema(
      "state",
      "State",
      TASK_STATES.map((state) => ({ name: state, label: state }))
    ),
    related_nodes: buildFieldSchema("related_nodes", "Related nodes"),
    progress: buildFieldSchema("progress", "Progress"),
    workflow: buildFieldSchema(WORKFLOW_FIELD, "Workflow"),
    workflow_type: buildFieldSchema(WORKFLOW_TYPE_FIELD, "Type", [
      { name: WORKFLOW_TYPE_FILTER_ALL, label: "All" },
      ...WORKFLOW_TYPES.map((workflowType) => ({
        name: workflowType,
        label: WORKFLOW_TYPE_LABELS[workflowType],
      })),
    ]),
    updated_at: buildFieldSchema("updated_at", "Updated at"),
  };
}

export type TaskFieldSchemas = ReturnType<typeof getTaskFieldSchemas>;

/** The columns a user can hide, in display order; every one is visible by default. */
export function getTaskColumnCandidates(
  fields: TaskFieldSchemas,
  { showRelatedNodes }: { showRelatedNodes: boolean }
): ColumnCandidate[] {
  const columnFields = [
    fields.branch,
    fields.state,
    ...(showRelatedNodes ? [fields.related_nodes] : []),
    fields.progress,
    fields.workflow,
    fields.workflow_type,
    fields.updated_at,
  ];

  return columnFields.map((field) => ({
    name: field.name,
    label: field.label ?? field.name,
    fieldSchema: field,
    isDefaultVisible: true,
  }));
}

// Only a URL sets this filter, so it has a tag but no entry in the Filter picker.
const RELATED_NODE_FILTER_DEFINITION: FilterDefinition = {
  type: "attribute",
  schema: buildFieldSchema("node", "Related node"),
  isExactMatch: true,
};

/** The filters the task request accepts, in the order the Filter picker lists them. */
export function getTaskFilterDefinitions(fields: TaskFieldSchemas): {
  list: FilterDefinition[];
  byName: Record<string, FilterDefinition>;
} {
  const list: FilterDefinition[] = [
    { type: "attribute", schema: fields.branch, isExactMatch: true },
    { type: "attribute", schema: fields.state, isExactMatch: true },
    { type: "attribute", schema: fields.workflow, isExactMatch: true },
    { type: "attribute", schema: fields.workflow_type, isExactMatch: true },
    { type: "metadata-date", name: EXPECTED_START_FIELD, label: "Expected start" },
  ];

  return {
    list,
    byName: Object.fromEntries(
      [...list, RELATED_NODE_FILTER_DEFINITION].map((definition) => [
        getFilterDefinitionName(definition),
        definition,
      ])
    ),
  };
}

// The task request has no emptiness test, so the fields offer only the value condition.
export const TASK_FILTER_CONDITIONS: readonly FilterCondition[] = [FILTER_CONDITION.CONTAINS];
