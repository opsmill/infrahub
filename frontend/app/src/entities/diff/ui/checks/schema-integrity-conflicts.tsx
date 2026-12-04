import { isSchemaConflict, SchemaConflict } from "./schema-conflict";

export const SchemaIntegrityConflicts = ({ conflicts }: { conflicts: unknown[] }) => {
  return (
    <div className="rounded-md border bg-content p-2">
      {conflicts.filter(isSchemaConflict).map((conflict) => (
        <SchemaConflict key={conflict.id} {...conflict} />
      ))}
    </div>
  );
};
