import type { FilterDefinition } from "@/entities/nodes/object/domain/model/filter-definition";
import { getFilterDefinitionName } from "@/entities/nodes/object/domain/rules/filter-definition";
import {
  FILTER_CONDITION,
  type FilterCondition,
} from "@/entities/nodes/object/ui/filters/filter-condition-select";
import { ATTRIBUTE_KIND } from "@/entities/schema/domain/model/attribute-kind";
import type { AttributeSchema } from "@/entities/schema/domain/model/schema";
import {
  EXPECTED_START_FIELD,
  TASK_STATES,
  WORKFLOW_TYPE_LABELS,
  WORKFLOW_TYPES,
} from "@/entities/tasks/domain/model/task";

type Choice = { name: string; label: string };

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
  };
}

/** The task fields shown as columns; the request filters on `<name>__value` for each one it accepts. */
export function getTaskFieldSchemas(branchNames: string[]) {
  return {
    title: buildFieldSchema("title", "Title"),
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
    workflow: buildFieldSchema("workflow", "Workflow"),
    workflow_type: buildFieldSchema(
      "workflow_type",
      "Type",
      WORKFLOW_TYPES.map((workflowType) => ({
        name: workflowType,
        label: WORKFLOW_TYPE_LABELS[workflowType],
      }))
    ),
    updated_at: buildFieldSchema("updated_at", "Updated at"),
  };
}

export type TaskFieldSchemas = ReturnType<typeof getTaskFieldSchemas>;

// Set by the object "tasks" link only, so it has a tag but no entry in the Filter picker.
const RELATED_NODE_FILTER_DEFINITION: FilterDefinition = {
  type: "attribute",
  schema: buildFieldSchema("node", "Related node"),
};

/** The filters the task request accepts, in the order the Filter picker lists them. */
export function getTaskFilterDefinitions(fields: TaskFieldSchemas): {
  list: FilterDefinition[];
  byName: Record<string, FilterDefinition>;
} {
  const list: FilterDefinition[] = [
    { type: "attribute", schema: fields.branch },
    { type: "attribute", schema: fields.state },
    { type: "attribute", schema: fields.workflow },
    { type: "attribute", schema: fields.workflow_type },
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

// The request takes one exact value per field and no emptiness test, so the attribute fields offer
// only the value condition; the period offers its date conditions.
export const TASK_FILTER_CONDITIONS: readonly FilterCondition[] = [
  FILTER_CONDITION.CONTAINS,
  FILTER_CONDITION.AFTER,
  FILTER_CONDITION.BEFORE,
  FILTER_CONDITION.BETWEEN,
];
