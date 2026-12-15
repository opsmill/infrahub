import { useAtomValue } from "jotai";

import { Badge } from "@/shared/components/ui/badge";
import { Id } from "@/shared/components/ui/id";

import { schemaKindLabelState } from "@/entities/schema/stores/schemaKindLabel.atom";

interface SchemaConflictProps {
  id: string;
  kind: string;
  name: string;
  type: string;
}

/** The conflicts are stored as JSON, so each one is checked before it is rendered. */
export const isSchemaConflict = (value: unknown): value is SchemaConflictProps =>
  typeof value === "object" &&
  value !== null &&
  "id" in value &&
  typeof value.id === "string" &&
  "kind" in value &&
  typeof value.kind === "string" &&
  "name" in value &&
  typeof value.name === "string" &&
  "type" in value &&
  typeof value.type === "string";

export const SchemaConflict = ({ id, kind, name, type }: SchemaConflictProps) => {
  const schemaLabels = useAtomValue(schemaKindLabelState);

  return (
    <div className="flex flex-col gap-2">
      <div className="flex items-center">
        <Badge className="mr-2">{schemaLabels[kind]}</Badge>

        <Id id={id} kind={kind} />
      </div>

      <div className="flex">
        <div className="min-w-40 font-semibold text-foreground-muted">Name</div>
        <div>{name}</div>
      </div>

      <div className="flex">
        <div className="min-w-40 font-semibold text-foreground-muted">Type</div>
        <div>{type}</div>
      </div>
    </div>
  );
};
