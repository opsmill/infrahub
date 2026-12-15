import { createBrowserRouter, Navigate, Outlet } from "react-router";
import { Slide, ToastContainer } from "react-toastify";

import { ReactAriaRouterProvider } from "@/app/providers/react-aria-router-provider";

import { ErrorBoundaryRouter } from "@/shared/components/errors/error-boundary-router";
import { NavigateKeepingSearch } from "@/shared/components/utils/navigate-keeping-search";

import { ARTIFACT_OBJECT } from "@/entities/artifacts/domain/model/artifact";
import { RequireAuth } from "@/entities/authentication/ui/require-auth";
import { BranchesProvider } from "@/entities/branches/ui/branches-provider";
import { SchemaProvider } from "@/entities/schema/ui/providers/schema-provider";
import {
  LEGACY_SCHEMA_CHANGES_SEGMENT,
  SCHEMA_MIGRATIONS_PATH,
} from "@/entities/schema-changes/ui/routing/schema-migrations-urls";
import { SEARCH_RESULTS_PATH } from "@/entities/search/ui/routing/search-results-urls";

export const router = createBrowserRouter([
  {
    path: "",
    errorElement: <ErrorBoundaryRouter />,
    element: (
      <ReactAriaRouterProvider>
        <ToastContainer
          hideProgressBar
          transition={Slide}
          autoClose={5000}
          closeOnClick={false}
          newestOnTop
          position="bottom-right"
        />
        <Outlet />
      </ReactAriaRouterProvider>
    ),
    children: [
      {
        path: "",
        element: (
          <RequireAuth>
            <BranchesProvider>
              <SchemaProvider>
                <Outlet />
              </SchemaProvider>
            </BranchesProvider>
          </RequireAuth>
        ),
        children: [
          {
            path: "/",
            lazy: () => import("@/pages/app-layout"),
            children: [
              {
                index: true,
                lazy: () => import("@/pages/homepage"),
              },
              {
                path: "/branches",
                children: [
                  {
                    index: true,
                    lazy: () => import("@/pages/branches"),
                  },
                  {
                    path: ":branchName",
                    lazy: () => import("@/pages/branches/details"),
                    children: [
                      {
                        index: true,
                        lazy: () => import("@/pages/branches/branch-details/details-tab"),
                      },
                      {
                        path: "data",
                        lazy: () => import("@/pages/branches/branch-details/data-tab"),
                      },
                      {
                        path: "files",
                        lazy: () => import("@/pages/branches/branch-details/files-tab"),
                      },
                      {
                        path: "artifacts",
                        lazy: () => import("@/pages/branches/branch-details/artifacts-tab"),
                      },
                      {
                        path: "schema",
                        lazy: () => import("@/pages/branches/branch-details/schema-tab"),
                      },
                      {
                        path: "schema-migrations",
                        lazy: () => import("@/pages/branches/branch-details/schema-migrations-tab"),
                      },
                      {
                        path: LEGACY_SCHEMA_CHANGES_SEGMENT,
                        element: <NavigateKeepingSearch to="../schema-migrations" />,
                      },
                      {
                        // Redirect /branches/:branchName/<unknown> back to the branch's index tab.
                        // `.` resolves to the parent matched route, i.e. /branches/:branchName.
                        path: "*",
                        element: <Navigate to="." replace />,
                      },
                    ],
                  },
                ],
              },
              {
                path: "/activities",
                children: [
                  {
                    index: true,
                    lazy: () => import("@/pages/activities"),
                  },
                  {
                    path: ":activityId",
                    lazy: () => import("@/pages/activities/details"),
                  },
                ],
              },
              {
                path: "/objects",
                children: [
                  {
                    path: `${ARTIFACT_OBJECT}/:artifactId`,
                    children: [
                      {
                        index: true,
                        lazy: () => import("@/pages/objects/CoreArtifact/artifact-details"),
                      },
                    ],
                  },
                  {
                    path: ":objectKind",
                    lazy: () => import("@/pages/objects/layout"),
                    children: [
                      {
                        index: true,
                        lazy: () => import("@/pages/objects/object-items"),
                      },
                      {
                        path: ":objectId",
                        lazy: () => import("@/pages/objects/object-details-page"),
                        children: [
                          {
                            index: true,
                            lazy: () => import("@/pages/objects/object-details/details"),
                          },
                          {
                            path: "tasks",
                            children: [
                              {
                                index: true,
                                lazy: () => import("@/pages/objects/object-details/tasks"),
                              },
                              {
                                path: ":taskId",
                                lazy: () => import("@/pages/objects/object-details/task-details"),
                              },
                            ],
                          },
                          {
                            path: "repository_objects",
                            lazy: () => import("@/pages/objects/object-details/repository-objects"),
                          },
                          {
                            path: "repository_commits",
                            lazy: () => import("@/pages/objects/object-details/repository-commits"),
                          },
                          {
                            path: ":relationshipName",
                            lazy: () => import("@/pages/objects/object-details/relationship"),
                          },
                          {
                            // Redirect /objects/:kind/:id/<unknown> back to the index.
                            path: "*",
                            element: <Navigate to="." replace />,
                          },
                        ],
                      },
                      {
                        path: ":objectId/convert",
                        lazy: () => import("@/pages/objects/object-convert"),
                      },
                    ],
                  },
                ],
              },
              {
                path: "/profile",
                lazy: () => import("@/pages/profile"),
                children: [
                  {
                    index: true,
                    lazy: () => import("@/pages/profile/profile-tab"),
                  },
                  {
                    path: "tokens",
                    lazy: () => import("@/pages/profile/tokens-tab"),
                  },
                  {
                    path: "password",
                    lazy: () => import("@/pages/profile/password-tab"),
                  },
                  {
                    path: "*",
                    element: <Navigate to="/profile" replace />,
                  },
                ],
              },
              {
                path: "/global-preferences",
                lazy: () => import("@/pages/global-preferences"),
              },
              {
                path: SEARCH_RESULTS_PATH,
                lazy: () => import("@/pages/search"),
              },
              {
                path: "/proposed-changes",
                children: [
                  {
                    index: true,
                    lazy: () => import("@/pages/proposed-changes/items"),
                  },
                  {
                    path: "new",
                    lazy: () => import("@/pages/proposed-changes/new"),
                  },
                  {
                    path: ":proposedChangeId",
                    lazy: () => import("@/pages/proposed-changes/details"),
                    children: [
                      {
                        index: true,
                        lazy: () =>
                          import("@/pages/proposed-changes/proposed-change-details/overview"),
                      },
                      {
                        path: "data",
                        lazy: () => import("@/pages/proposed-changes/proposed-change-details/data"),
                      },
                      {
                        path: "files",
                        lazy: () =>
                          import("@/pages/proposed-changes/proposed-change-details/files"),
                      },
                      {
                        path: "artifacts",
                        lazy: () =>
                          import("@/pages/proposed-changes/proposed-change-details/artifacts"),
                      },
                      {
                        path: "schema",
                        lazy: () =>
                          import("@/pages/proposed-changes/proposed-change-details/schema"),
                      },
                      {
                        path: "schema-migrations",
                        lazy: () =>
                          import(
                            "@/pages/proposed-changes/proposed-change-details/schema-migrations"
                          ),
                      },
                      {
                        path: LEGACY_SCHEMA_CHANGES_SEGMENT,
                        element: <NavigateKeepingSearch to="../schema-migrations" />,
                      },
                      {
                        path: "checks",
                        lazy: () =>
                          import("@/pages/proposed-changes/proposed-change-details/checks"),
                      },
                      {
                        path: "tasks",
                        children: [
                          {
                            index: true,
                            lazy: () =>
                              import("@/pages/proposed-changes/proposed-change-details/tasks"),
                          },
                          {
                            path: ":taskId",
                            lazy: () =>
                              import(
                                "@/pages/proposed-changes/proposed-change-details/task-details"
                              ),
                          },
                        ],
                      },
                      {
                        // Redirect unknown sub-paths back to the proposed-change overview.
                        path: "*",
                        element: <Navigate to="." replace />,
                      },
                    ],
                  },
                ],
              },
              {
                path: "/tasks",
                children: [
                  {
                    lazy: () => import("@/pages/tasks/layout"),
                    children: [
                      {
                        index: true,
                        lazy: () => import("@/pages/tasks"),
                      },
                      {
                        path: "scheduled",
                        lazy: () => import("@/pages/tasks/scheduled"),
                      },
                    ],
                  },
                  {
                    path: ":taskId",
                    lazy: () => import("@/pages/tasks/task-details"),
                  },
                ],
              },
              {
                path: "graphql",
                children: [
                  {
                    index: true,
                    lazy: () => import("@/pages/graphql"),
                  },
                  {
                    path: ":branch",
                    lazy: () => import("@/pages/graphql/redirect-to-graphql-sandbox-page"),
                  },
                ],
              },
              {
                path: "/resource-manager",
                children: [
                  {
                    index: true,
                    lazy: () => import("@/pages/resource-manager"),
                  },
                  {
                    path: ":resourcePoolId",
                    lazy: () => import("@/pages/resource-manager/resource-pool-details"),
                    children: [
                      {
                        path: "resources/:resourceId",
                      },
                      {
                        path: "ranges/:rangeId",
                      },
                    ],
                  },
                ],
              },
              {
                path: "/path-traversal",
                lazy: () => import("@/pages/path-traversal"),
              },
              {
                path: "/schema",
                lazy: () => import("@/pages/schema/layout"),
                children: [
                  {
                    index: true,
                    lazy: () => import("@/pages/schema/list"),
                  },
                  {
                    path: "graph",
                    lazy: () => import("@/pages/schema/graph"),
                  },
                ],
              },
              {
                path: SCHEMA_MIGRATIONS_PATH,
                lazy: () => import("@/pages/schema-migrations"),
              },
              {
                path: `/${LEGACY_SCHEMA_CHANGES_SEGMENT}`,
                element: <NavigateKeepingSearch to={SCHEMA_MIGRATIONS_PATH} />,
              },
              {
                path: "ipam",
                children: [
                  {
                    path: "namespaces",
                    children: [
                      {
                        index: true,
                        lazy: () => import("@/pages/ipam/ipam-namespace-list-page"),
                      },
                      {
                        path: ":objectKind",
                        lazy: () => import("@/pages/objects/layout"),
                        children: [
                          {
                            path: ":objectId",
                            lazy: () => import("@/pages/objects/object-details-page"),
                            children: [
                              {
                                index: true,
                                lazy: () => import("@/pages/objects/object-details/details"),
                              },
                              {
                                path: "tasks",
                                children: [
                                  {
                                    index: true,
                                    lazy: () => import("@/pages/objects/object-details/tasks"),
                                  },
                                  {
                                    path: ":taskId",
                                    lazy: () =>
                                      import("@/pages/objects/object-details/task-details"),
                                  },
                                ],
                              },
                              {
                                path: "repository_objects",
                                lazy: () =>
                                  import("@/pages/objects/object-details/repository-objects"),
                              },
                              {
                                path: "repository_commits",
                                lazy: () =>
                                  import("@/pages/objects/object-details/repository-commits"),
                              },
                              {
                                path: ":relationshipName",
                                lazy: () => import("@/pages/objects/object-details/relationship"),
                              },
                              {
                                path: "*",
                                element: <Navigate to="." replace />,
                              },
                            ],
                          },
                        ],
                      },
                    ],
                  },
                ],
              },
              {
                path: "ipam",
                lazy: () => import("@/pages/ipam/ipam-layout"),
                children: [
                  {
                    index: true,
                    lazy: () => import("@/pages/ipam/ipam-ip-prefixes-list-page"),
                  },
                  {
                    path: "ip_prefixes",
                    lazy: () => import("@/pages/ipam/ipam-ip-prefixes-list-page"),
                  },
                  {
                    path: "ip_addresses",
                    lazy: () => import("@/pages/ipam/ipam-ip-addresses-list-page"),
                  },
                  {
                    path: ":objectKind/:objectId",
                    lazy: () => import("@/pages/ipam/ipam-details-layout"),
                    children: [
                      {
                        index: true,
                        lazy: () => import("@/pages/ipam/ipam-details-index-page"),
                      },
                      {
                        path: ":relationshipName",
                        lazy: () => import("@/pages/ipam/ipam-details-relationship-page"),
                      },
                      {
                        path: "details",
                        lazy: () => import("@/pages/ipam/ipam-details-page"),
                      },
                    ],
                  },
                ],
              },
              {
                path: "role-management",
                lazy: () => import("@/pages/role-management/layout"),
                children: [
                  {
                    index: true,
                    lazy: () => import("@/pages/role-management/accounts"),
                  },
                  {
                    path: "groups",
                    lazy: () => import("@/pages/role-management/groups"),
                  },
                  {
                    path: "roles",
                    lazy: () => import("@/pages/role-management/roles"),
                  },
                  {
                    path: "global-permissions",
                    lazy: () => import("@/pages/role-management/global-permissions"),
                  },
                  {
                    path: "object-permissions",
                    lazy: () => import("@/pages/role-management/object-permissions"),
                  },
                ],
              },
              {
                path: "*",
                element: <Navigate to="/" />,
              },
            ],
          },
          {
            path: "*",
            element: <Navigate to="/" />,
          },
        ],
      },
      {
        path: "/login",
        lazy: () => import("@/pages/login"),
      },
      {
        path: "auth/:protocol/:provider/callback",
        lazy: () => import("@/pages/auth-callback"),
      },
    ],
  },
]);
