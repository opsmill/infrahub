import { BreadcrumbItem, Breadcrumbs } from "@infrahub/ui";

import { useAppHref } from "@/entities/navigation/ui/routing/use-app-href";

export function BreadcrumbAccountProfile() {
  const href = useAppHref();
  return (
    <Breadcrumbs data-testid="breadcrumb-profile">
      <BreadcrumbItem href={href("/profile")}>Account settings</BreadcrumbItem>
    </Breadcrumbs>
  );
}
