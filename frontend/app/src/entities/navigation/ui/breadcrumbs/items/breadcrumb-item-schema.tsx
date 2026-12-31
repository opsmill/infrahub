import { BreadcrumbItem } from "@infrahub/ui";

import { useObjectUrls } from "@/entities/nodes/object/ui/routing/object-urls";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

export function BreadcrumbItemSchema({ kind }: { kind: string }) {
  const objectUrls = useObjectUrls();
  const { schema } = useSchema(kind);

  if (!schema) return null;

  return <BreadcrumbItem href={objectUrls.details(kind)}>{schema.label}</BreadcrumbItem>;
}
