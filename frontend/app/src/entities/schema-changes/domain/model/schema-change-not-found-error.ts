export class SchemaChangeNotFoundError extends Error {
  readonly schemaChangeId: string;
  readonly branchName: string;

  constructor({ schemaChangeId, branchName }: { schemaChangeId: string; branchName: string }) {
    super(`Branch ${branchName} has no schema change with the ID ${schemaChangeId}`);
    this.name = "SchemaChangeNotFoundError";
    this.schemaChangeId = schemaChangeId;
    this.branchName = branchName;
  }
}
