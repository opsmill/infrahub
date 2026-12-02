import { SchemaConflict } from "./schema-conflict";

export const SchemaIntegrityConflicts = ({ conflicts }: { conflicts: unknown[] }) => {
  return (
    <div className="rounded-md border bg-content p-2">
      {conflicts.map((conflict: any) => {
        return <SchemaConflict key={conflict.id} {...conflict} />;
      })}
    </div>
  );
};
