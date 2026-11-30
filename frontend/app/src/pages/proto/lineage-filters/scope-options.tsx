import {
  ATTRIBUTE_FIELDS,
  type LineageField,
  type LineageScope,
  OBJECT_LABEL,
  RELATIONSHIP_FIELDS,
} from "./data";

type ScopeOption = { id: string; label: string; scope: LineageScope };

export const BROAD_SCOPES: ScopeOption[] = [
  { id: "node", label: OBJECT_LABEL, scope: { type: "node" } },
  { id: "any-attribute", label: "Any attribute", scope: { type: "any-attribute" } },
  { id: "any-relationship", label: "Any relationship", scope: { type: "any-relationship" } },
];

export const SCOPE_GROUPS: Array<{ title: string | null; options: ScopeOption[] }> = [
  { title: null, options: BROAD_SCOPES },
  {
    title: "Attributes",
    options: ATTRIBUTE_FIELDS.map((f) => ({
      id: f.name,
      label: f.label,
      scope: { type: "field", field: f.name as LineageField },
    })),
  },
  {
    title: "Relationships",
    options: RELATIONSHIP_FIELDS.map((f) => ({
      id: f.name,
      label: f.label,
      scope: { type: "field", field: f.name as LineageField },
    })),
  },
];

export function scopeFromId(id: string): LineageScope {
  for (const group of SCOPE_GROUPS) {
    const option = group.options.find((o) => o.id === id);
    if (option) return option.scope;
  }
  return { type: "node" };
}
