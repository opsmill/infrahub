import { createBrowserRouter, Navigate, Outlet } from "react-router";
import { Slide, ToastContainer } from "react-toastify";

import { ReactAriaRouterProvider } from "@/app/providers/react-aria-router-provider";

import { ErrorBoundaryRouter } from "@/shared/components/errors/error-boundary-router";

import { ARTIFACT_OBJECT } from "@/entities/artifacts/domain/model/artifact";
import { RequireAuth } from "@/entities/authentication/ui/require-auth";
import { BranchesProvider } from "@/entities/branches/ui/branches-provider";
import { SchemaProvider } from "@/entities/schema/ui/providers/schema-provider";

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
              // PROTO link-permission: remove with src/pages/proto/link-permission
              {
                path: "/proto/link-permission",
                lazy: () => import("@/pages/proto/link-permission"),
              },
              // PROTO relationship-tab-metadata: remove with src/pages/proto/relationship-tab-metadata
              {
                path: "/proto/relationship-tab-metadata",
                lazy: () => import("@/pages/proto/relationship-tab-metadata"),
              },
              // PROTO read-only-access: remove with src/pages/proto/read-only-access
              {
                path: "/proto/read-only-access",
                lazy: () => import("@/pages/proto/read-only-access"),
              },
              // PROTO metadata-popover: remove with src/pages/proto/metadata-popover
              {
                path: "/proto/metadata-popover",
                lazy: () => import("@/pages/proto/metadata-popover"),
              },
              // PROTO object-permission-form: remove with src/pages/proto/object-permission-form
              {
                path: "/proto/object-permission-form",
                lazy: () => import("@/pages/proto/object-permission-form"),
              },
              // PROTO diff-ownership: remove with src/pages/proto/diff-ownership
              {
                path: "/proto/diff-ownership",
                lazy: () => import("@/pages/proto/diff-ownership"),
              },
              // PROTO bulk-owners-sources: remove with src/pages/proto/bulk-owners-sources
              {
                path: "/proto/bulk-owners-sources",
                lazy: () => import("@/pages/proto/bulk-owners-sources"),
              },
              // PROTO form-advanced-settings: remove with src/pages/proto/form-advanced-settings
              {
                path: "/proto/form-advanced-settings",
                lazy: () => import("@/pages/proto/form-advanced-settings"),
              },
              // PROTO profile-details-ownership: remove with src/pages/proto/profile-details-ownership
              {
                path: "/proto/profile-details-ownership",
                lazy: () => import("@/pages/proto/profile-details-ownership"),
              },
              // PROTO lineage-filters: remove with src/pages/proto/lineage-filters
              {
                path: "/proto/lineage-filters",
                lazy: () => import("@/pages/proto/lineage-filters"),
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
                    index: true,
                    lazy: () => import("@/pages/tasks"),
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
