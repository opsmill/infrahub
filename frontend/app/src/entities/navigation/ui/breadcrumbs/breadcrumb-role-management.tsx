import { BreadcrumbItem, Breadcrumbs } from "@infrahub/ui";
import { matchPath, useLocation } from "react-router";

import { useAppHref } from "@/entities/navigation/ui/routing/use-app-href";
import {
  ROLE_MANAGEMENT_PATH,
  ROLE_MANAGEMENT_TABS,
} from "@/entities/role-manager/ui/routing/role-management-tabs";

export function BreadcrumbRoleManagement() {
  const href = useAppHref();
  const { pathname } = useLocation();
  const currentTab = ROLE_MANAGEMENT_TABS.find(({ path }) => matchPath(path, pathname));

  return (
    <Breadcrumbs data-testid="breadcrumb-role-management">
      <BreadcrumbItem href={href(ROLE_MANAGEMENT_PATH)}>Users & Permissions</BreadcrumbItem>
      {currentTab && (
        <BreadcrumbItem href={href(currentTab.path)}>{currentTab.label}</BreadcrumbItem>
      )}
    </Breadcrumbs>
  );
}
