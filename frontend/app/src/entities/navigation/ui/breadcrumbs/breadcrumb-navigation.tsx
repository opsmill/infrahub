import { matchPath, useLocation } from "react-router";

import { BreadcrumbAccountProfile } from "@/entities/navigation/ui/breadcrumbs/breadcrumb-account-profile";
import { BreadcrumbActivities } from "@/entities/navigation/ui/breadcrumbs/breadcrumb-activities";
import { BreadcrumbBranches } from "@/entities/navigation/ui/breadcrumbs/breadcrumb-branches";
import { BreadcrumbGlobalPreferences } from "@/entities/navigation/ui/breadcrumbs/breadcrumb-global-preferences";
import { BreadcrumbGraphql } from "@/entities/navigation/ui/breadcrumbs/breadcrumb-graphql";
import { BreadcrumbIpNamespaces } from "@/entities/navigation/ui/breadcrumbs/breadcrumb-ip-namespaces";
import { BreadcrumbIpam } from "@/entities/navigation/ui/breadcrumbs/breadcrumb-ipam";
import { BreadcrumbObjects } from "@/entities/navigation/ui/breadcrumbs/breadcrumb-objects";
import { BreadcrumbProposedChanges } from "@/entities/navigation/ui/breadcrumbs/breadcrumb-proposed-changes";
import { BreadcrumbResourceManager } from "@/entities/navigation/ui/breadcrumbs/breadcrumb-resource-manager";
import { BreadcrumbRoleManagement } from "@/entities/navigation/ui/breadcrumbs/breadcrumb-role-management";
import { BreadcrumbSchemaViewer } from "@/entities/navigation/ui/breadcrumbs/breadcrumb-schema-viewer";
import { BreadcrumbSearchResults } from "@/entities/navigation/ui/breadcrumbs/breadcrumb-search-results";
import { BreadcrumbTasks } from "@/entities/navigation/ui/breadcrumbs/breadcrumb-tasks";
import { ROLE_MANAGEMENT_PATH } from "@/entities/role-manager/ui/routing/role-management-tabs";
import { SEARCH_RESULTS_PATH } from "@/entities/search/ui/routing/search-results-urls";
import { TASK_LIST_PATH } from "@/entities/tasks/ui/routing/task-urls";

export function BreadcrumbNavigation() {
  const { pathname } = useLocation();

  if (matchPath({ path: "/branches", end: false }, pathname)) {
    return <BreadcrumbBranches />;
  }

  if (matchPath({ path: "/ipam/namespaces", end: false }, pathname)) {
    return <BreadcrumbIpNamespaces />;
  }

  if (matchPath({ path: "/ipam", end: false }, pathname)) {
    return <BreadcrumbIpam />;
  }

  if (matchPath({ path: "/activities", end: false }, pathname)) {
    return <BreadcrumbActivities />;
  }

  if (matchPath({ path: "/profile" }, pathname)) {
    return <BreadcrumbAccountProfile />;
  }

  if (matchPath({ path: "/proposed-changes", end: false }, pathname)) {
    return <BreadcrumbProposedChanges />;
  }

  if (matchPath({ path: TASK_LIST_PATH, end: false }, pathname)) {
    return <BreadcrumbTasks />;
  }

  if (matchPath({ path: "/graphql", end: false }, pathname)) {
    return <BreadcrumbGraphql />;
  }

  if (matchPath({ path: "/resource-manager", end: false }, pathname)) {
    return <BreadcrumbResourceManager />;
  }

  if (matchPath({ path: "/schema" }, pathname)) {
    return <BreadcrumbSchemaViewer />;
  }

  if (matchPath({ path: ROLE_MANAGEMENT_PATH, end: false }, pathname)) {
    return <BreadcrumbRoleManagement />;
  }

  if (matchPath({ path: "/global-preferences" }, pathname)) {
    return <BreadcrumbGlobalPreferences />;
  }

  if (matchPath({ path: SEARCH_RESULTS_PATH }, pathname)) {
    return <BreadcrumbSearchResults />;
  }

  return <BreadcrumbObjects />;
}
