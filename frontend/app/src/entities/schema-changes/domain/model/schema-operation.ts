import { SchemaOperationSection } from "@/shared/api/graphql/generated/types";

export const ELEMENT_NAME_PROPERTY = "name";
export const ELEMENT_OPTIONAL_PROPERTY = "optional";
export const ELEMENT_UNIQUE_PROPERTY = "unique";

export const SECTION_WORD = {
  [SchemaOperationSection.ATTRIBUTES]: "attribute",
  [SchemaOperationSection.RELATIONSHIPS]: "relationship",
} as const;

export type OperationDiffStatus = "ADDED" | "REMOVED" | "UPDATED";

export interface OperationDiffRow {
  property: string;
  before: string;
  after: string;
}

export interface OperationDiff {
  status: OperationDiffStatus;
  rows: OperationDiffRow[];
}

export type OperationChange =
  | { type: "added" }
  | { type: "removed" }
  | { type: "updated"; property: string; before: string; after: string };
