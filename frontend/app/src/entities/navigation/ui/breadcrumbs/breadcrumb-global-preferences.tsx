import { BreadcrumbItem, Breadcrumbs } from "@infrahub/ui";

import { useAppHref } from "@/entities/navigation/ui/routing/use-app-href";

export function BreadcrumbGlobalPreferences() {
  const href = useAppHref();
  return (
    <Breadcrumbs data-testid="breadcrumb-global-preferences">
      <BreadcrumbItem href={href("/global-preferences")}>Global preferences</BreadcrumbItem>
    </Breadcrumbs>
  );
}
