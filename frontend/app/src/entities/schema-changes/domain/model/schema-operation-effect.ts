/** What an operation did to the data, from the worst: a failure, a deletion, a change, or nothing. */
export const OPERATION_EFFECTS = [
  "FAILED",
  "DELETED_DATA",
  "CHANGED_DATA",
  "DATA_NOT_COUNTED",
  "NO_DATA_CHANGE",
  "NO_MIGRATION",
] as const;

export type OperationEffect = (typeof OPERATION_EFFECTS)[number];
