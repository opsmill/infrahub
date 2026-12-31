import { BreadcrumbItem, Breadcrumbs } from "@infrahub/ui";

import { useAppHref } from "@/shared/routing/use-app-href";

export function BreadcrumbGraphql() {
  const href = useAppHref();
  return (
    <Breadcrumbs data-testid="breadcrumb-graphql">
      <BreadcrumbItem href={href("/graphql")}>GraphQL Sandbox</BreadcrumbItem>
    </Breadcrumbs>
  );
}
