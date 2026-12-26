import {
  SchemaChangeInvalidOperationReason,
  SchemaOperationNodeType,
  SchemaOperationSection,
  SchemaOperationType,
} from "@/shared/api/graphql/generated/types";

import type {
  InvalidOperation,
  SchemaChangeOperation,
} from "@/entities/schema-changes/domain/model/schema-change";
import {
  ELEMENT_NAME_PROPERTY,
  ELEMENT_OPTIONAL_PROPERTY,
  ELEMENT_UNIQUE_PROPERTY,
  type OperationChange,
  type OperationDiff,
  SECTION_WORD,
} from "@/entities/schema-changes/domain/model/schema-operation";
import {
  EMPTY_SCHEMA_VALUE,
  formatSchemaValue,
  getDefinitionProperties,
  getElementDefinitionSummary,
  getRenamedKind,
} from "@/entities/schema-changes/domain/rules/schema-value";

function getSectionWord(operation: SchemaChangeOperation) {
  return operation.section ? SECTION_WORD[operation.section] : "element";
}

function getElementPropertyTitle(operation: SchemaChangeOperation): string {
  const element = operation.element_name ?? "";
  const { kind, property_name: property, value } = operation;

  if (property === ELEMENT_NAME_PROPERTY && typeof value === "string") {
    return `Rename the ${getSectionWord(operation)} ${element} of ${kind} to ${value}`;
  }
  if (property === ELEMENT_OPTIONAL_PROPERTY && typeof value === "boolean") {
    return `Make ${element} of ${kind} ${value ? "optional" : "mandatory"}`;
  }
  if (property === ELEMENT_UNIQUE_PROPERTY && typeof value === "boolean") {
    return `Make ${element} of ${kind} ${value ? "unique" : "not unique"}`;
  }
  return `Change ${property ?? "a property"} of ${kind}.${element}`;
}

/** The operation in words, for example "Make shortname of LocationSite mandatory". */
export function getOperationTitle(operation: SchemaChangeOperation): string {
  const { kind } = operation;
  const element = operation.element_name ?? "";

  switch (operation.operation_type) {
    case SchemaOperationType.NODE_ADD:
      return operation.node_type === SchemaOperationNodeType.GENERIC
        ? `Add the generic ${kind}`
        : `Add the kind ${kind}`;
    case SchemaOperationType.NODE_REMOVE:
      return `Remove the kind ${kind}`;
    case SchemaOperationType.NODE_RENAME: {
      const renamed = getRenamedKind(operation.value);
      return renamed ? `Rename the kind ${kind} to ${renamed}` : `Rename the kind ${kind}`;
    }
    case SchemaOperationType.NODE_PROPERTY:
      return `Change ${operation.property_name ?? "a property"} of ${kind}`;
    case SchemaOperationType.ELEMENT_ADD:
      return `Add the ${getSectionWord(operation)} ${element} to ${kind}`;
    case SchemaOperationType.ELEMENT_REMOVE:
      return `Remove the ${getSectionWord(operation)} ${element} from ${kind}`;
    case SchemaOperationType.ELEMENT_PROPERTY:
      return getElementPropertyTitle(operation);
  }
}

/**
 * Why the operation no longer fits the schema of the branch, for example "the attribute was
 * removed from the branch".
 */
export function getInvalidOperationReason(
  operation: SchemaChangeOperation,
  { reason, current_value: currentValue }: InvalidOperation
): string {
  const element = operation.element_name ? getSectionWord(operation) : "kind";
  switch (reason) {
    case SchemaChangeInvalidOperationReason.ELEMENT_REMOVED:
      return `the ${element} was removed from the branch`;
    case SchemaChangeInvalidOperationReason.ELEMENT_EXISTS:
      return `the ${element} already exists on the branch`;
    case SchemaChangeInvalidOperationReason.VALUE_CHANGED:
      return `the value changed on the branch to ${formatSchemaValue(currentValue)}`;
  }
}

/** The kind, or the kind and the attribute or relationship, that the operation changes. */
export function getOperationPath(operation: SchemaChangeOperation): string {
  return operation.element_name ? `${operation.kind}.${operation.element_name}` : operation.kind;
}

/** What an added attribute or relationship is, for example "Number, optional", or null for any other operation. */
export function getAddedElementSummary(operation: SchemaChangeOperation): string | null {
  if (operation.operation_type !== SchemaOperationType.ELEMENT_ADD) return null;
  return getElementDefinitionSummary(
    operation.value,
    operation.section === SchemaOperationSection.RELATIONSHIPS
  );
}

/** The word for the section of an attribute or relationship operation, or null for a kind operation. */
export function getOperationSectionWord(operation: SchemaChangeOperation): string | null {
  return operation.element_name ? getSectionWord(operation) : null;
}

function getUpdatedValues(operation: SchemaChangeOperation) {
  if (operation.operation_type === SchemaOperationType.NODE_RENAME) {
    return {
      property: "kind",
      before: operation.kind,
      after: getRenamedKind(operation.value) ?? formatSchemaValue(operation.value),
    };
  }
  return {
    property: operation.property_name ?? "",
    before: formatSchemaValue(operation.previous_value),
    after: formatSchemaValue(operation.value),
  };
}

/** What the operation changes, short enough for one line. */
export function getOperationChange(operation: SchemaChangeOperation): OperationChange {
  switch (operation.operation_type) {
    case SchemaOperationType.NODE_ADD:
    case SchemaOperationType.ELEMENT_ADD:
      return { type: "added" };
    case SchemaOperationType.NODE_REMOVE:
    case SchemaOperationType.ELEMENT_REMOVE:
      return { type: "removed" };
    case SchemaOperationType.NODE_RENAME:
    case SchemaOperationType.NODE_PROPERTY:
    case SchemaOperationType.ELEMENT_PROPERTY:
      return { type: "updated", ...getUpdatedValues(operation) };
  }
}

/** The schema diff of the operation: one row per property, with its value before and after. */
export function getOperationDiff(operation: SchemaChangeOperation): OperationDiff {
  const change = getOperationChange(operation);

  switch (change.type) {
    case "added":
      return {
        status: "ADDED",
        rows: getDefinitionProperties(operation.value).map(({ property, value }) => ({
          property,
          before: EMPTY_SCHEMA_VALUE,
          after: value,
        })),
      };
    case "removed":
      return {
        status: "REMOVED",
        rows: getDefinitionProperties(operation.previous_value).map(({ property, value }) => ({
          property,
          before: value,
          after: EMPTY_SCHEMA_VALUE,
        })),
      };
    case "updated":
      return {
        status: "UPDATED",
        rows: [{ property: change.property, before: change.before, after: change.after }],
      };
  }
}
