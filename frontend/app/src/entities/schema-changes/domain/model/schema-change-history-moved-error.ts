export class SchemaChangeHistoryMovedError extends Error {
  readonly schemaChangeId: string;
  readonly branchName: string;

  constructor({ schemaChangeId, branchName }: { schemaChangeId: string; branchName: string }) {
    super(
      `New schema changes on branch ${branchName} moved the schema change ${schemaChangeId} each time it was searched for`
    );
    this.name = "SchemaChangeHistoryMovedError";
    this.schemaChangeId = schemaChangeId;
    this.branchName = branchName;
  }
}
