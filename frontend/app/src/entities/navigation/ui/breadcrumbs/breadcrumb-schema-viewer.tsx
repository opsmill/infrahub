import { BreadcrumbItem, Breadcrumbs } from "@infrahub/ui";

import { useAppHref } from "@/entities/navigation/ui/routing/use-app-href";

export function BreadcrumbSchemaViewer() {
  const href = useAppHref();
  return (
    <Breadcrumbs data-testid="breadcrumb-schema">
      <BreadcrumbItem href={href("/schema")}>Schema</BreadcrumbItem>
    </Breadcrumbs>
  );
}
