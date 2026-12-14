import type { JsonValue } from "@/entities/schema-changes/domain/model/schema-change";

export const EMPTY_SCHEMA_VALUE = "-";

export interface SchemaProperty {
  property: string;
  value: string;
}

type JsonObject = { [key: string]: JsonValue };

function isJsonObject(value: JsonValue): value is JsonObject {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isScalar(value: JsonValue): value is string | number | boolean {
  return typeof value === "string" || typeof value === "number" || typeof value === "boolean";
}

function getElementName(value: JsonValue): string | null {
  if (!isJsonObject(value)) return null;
  const name = value.name;
  return typeof name === "string" ? name : null;
}

export function formatSchemaValue(value: JsonValue): string {
  if (value === null) return EMPTY_SCHEMA_VALUE;
  if (isScalar(value)) return String(value);
  if (Array.isArray(value)) {
    if (value.length === 0) return EMPTY_SCHEMA_VALUE;
    if (value.every(isScalar)) return value.map(String).join(", ");
    const names = value.map(getElementName);
    if (names.every((name) => name !== null)) return names.join(", ");
  }
  return JSON.stringify(value);
}

/** Splits a schema definition into one row per property, nested properties dotted, unset properties left out. */
export function getDefinitionProperties(definition: JsonValue, prefix = ""): SchemaProperty[] {
  if (!isJsonObject(definition)) {
    return definition === null ? [] : [{ property: prefix, value: formatSchemaValue(definition) }];
  }

  return Object.entries(definition).flatMap(([key, value]) => {
    const property = prefix ? `${prefix}.${key}` : key;
    if (value === null) return [];
    if (isJsonObject(value)) return getDefinitionProperties(value, property);
    return [{ property, value: formatSchemaValue(value) }];
  });
}

/** The full name of the kind that the value of a kind rename holds, or null when it holds none. */
export function getRenamedKind(value: JsonValue): string | null {
  if (!isJsonObject(value)) return null;
  const { name, namespace } = value;
  if (typeof name !== "string" || typeof namespace !== "string") return null;
  return `${namespace}${name}`;
}

/** The kind of an attribute definition and whether it is optional, or the peer and cardinality of a relationship one. */
export function getElementDefinitionSummary(
  definition: JsonValue,
  isRelationship: boolean
): string | null {
  if (!isJsonObject(definition)) return null;
  const parts = isRelationship
    ? [definition.peer, definition.cardinality]
    : [definition.kind, definition.optional === true ? "optional" : null];
  const words = parts.filter((part): part is string => typeof part === "string");
  return words.length > 0 ? words.join(", ") : null;
}
