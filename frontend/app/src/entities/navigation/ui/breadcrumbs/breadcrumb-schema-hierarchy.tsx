import { BreadcrumbItem } from "@infrahub/ui";

import { getObjectDetailsUrl } from "@/entities/nodes/object/ui/routing/object-urls";
import type { ModelSchema } from "@/entities/schema/domain/model/schema";
import { isGenericSchema } from "@/entities/schema/domain/rules/is-generic-schema";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

export interface BreadcrumbSchemaHierarchicalProps {
  schema: ModelSchema;
  descendantKinds?: Array<string>;
}

export function BreadcrumbSchemaHierarchy({
  schema,
  descendantKinds = [],
}: BreadcrumbSchemaHierarchicalProps) {
  const { schema: parentSchema } = useSchema(
    schema?.relationships?.find((rel) => rel.name === "parent")?.peer
  );

  if (isGenericSchema(schema)) {
    return null;
  }

  // A kind can be its own parent, directly or through other kinds.
  const visitedKinds = [...descendantKinds, schema.kind!];
  const isParentVisited = !!parentSchema && visitedKinds.includes(parentSchema.kind!);

  return (
    <>
      {parentSchema && !isParentVisited && (
        <BreadcrumbSchemaHierarchy schema={parentSchema} descendantKinds={visitedKinds} />
      )}
      <BreadcrumbItem href={getObjectDetailsUrl(schema.kind!)}>{schema.label}</BreadcrumbItem>
    </>
  );
}
