import { isSchemaConflict, SchemaConflict } from "./schema-conflict";

interface SchemaIntegrityConflictsProps {
  conflicts: unknown[];
}

export const SchemaIntegrityConflicts = ({ conflicts }: SchemaIntegrityConflictsProps) => {
  return (
    <div className="rounded-md border bg-content p-2">
      {conflicts.filter(isSchemaConflict).map((conflict) => (
        <SchemaConflict key={conflict.id} {...conflict} />
      ))}
    </div>
  );
};
