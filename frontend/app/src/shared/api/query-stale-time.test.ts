import type { QueryKey } from "@tanstack/react-query";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { queryClient } from "@/shared/api/rest/client";

import { getBranchActionStateQueryOptions } from "@/entities/branches/ui/queries/get-branch-action-state.query";
import { getBranchDetailsQueryOptions } from "@/entities/branches/ui/queries/get-branch-details.query";
import { getDiffSummaryQueryOptions } from "@/entities/diff/ui/queries/get-diff-summary.query";
import { getDiffThreadQueryOptions } from "@/entities/diff/ui/queries/get-diff-thread.query";
import { getDiffTreeInfiniteQueryOptions } from "@/entities/diff/ui/queries/get-diff-tree.query";
import { getValidatorsQueryOptions } from "@/entities/diff/ui/queries/get-validators.query";
import { getEventsQueryOptions } from "@/entities/events/ui/queries/get-events.query";
import { getGroupsQueryOptions } from "@/entities/groups/ui/queries/get-groups.query";
import { getNextIpAddressAvailableQueryOptions } from "@/entities/ipam/ip-addresses/ui/queries/get-next-ip-address-available.query";
import { getNextIpPrefixAvailableQueryOptions } from "@/entities/ipam/ip-prefixes/ui/queries/get-next-ip-prefix-available.query";
import { menuQueryOptions } from "@/entities/navigation/ui/queries/get-menu.query";
import { getNodeLabelQueryOptions } from "@/entities/nodes/object/ui/queries/get-display-label.query";
import { getObjectQueryOptions } from "@/entities/nodes/object/ui/queries/get-object.query";
import { getObjectForEditingQueryOptions } from "@/entities/nodes/object/ui/queries/get-object-for-editing.query";
import { getProfilesQueryOptions } from "@/entities/nodes/profiles/ui/queries/get-profiles.query";
import { getDefaultParentQueryOptions } from "@/entities/nodes/relationships/ui/queries/get-default-parent.query";
import { getObjectRelationshipsQueryOptions } from "@/entities/nodes/relationships/ui/queries/get-object-relationships.query";
import { getRelationshipCountQueryOptions } from "@/entities/nodes/relationships/ui/queries/get-relationship-count.query";
import { getRelationshipsInfiniteQueryOptions } from "@/entities/nodes/relationships/ui/queries/get-relationships.query";
import { getObjectPermissionsQueryOptions } from "@/entities/permission/ui/queries/get-object-permissions.query";
import { getObjectPermissionsBySubKindQueryOptions } from "@/entities/permission/ui/queries/get-object-permissions-by-sub-kind.query";
import { hasGlobalPermissionQueryOptions } from "@/entities/permission/ui/queries/has-global-permission.query";
import { getEffectivePreferencesQueryOptions } from "@/entities/preferences/ui/queries/get-effective-preferences.query";
import { getGlobalPreferencesQueryOptions } from "@/entities/preferences/ui/queries/get-global-preferences.query";
import { getProposedChangeAvailableActionsQueryOptions } from "@/entities/proposed-changes/ui/queries/get-proposed-change-available-actions.query";
import { getProposedChangeDetailsQueryOptions } from "@/entities/proposed-changes/ui/queries/get-proposed-change-details.query";
import { getProposedChangesInfiniteQueryOptions } from "@/entities/proposed-changes/ui/queries/get-proposed-changes.query";
import { getRepositoryActivityQueryOptions } from "@/entities/repository/ui/queries/get-repository-activity.query";
import { getRepositoryPushStateQueryOptions } from "@/entities/repository/ui/queries/get-repository-push-state.query";
import { getNumberPoolQueryOptions } from "@/entities/resource-manager/ui/queries/get-number-pool.query";
import { getNumberPoolsQueryOptions } from "@/entities/resource-manager/ui/queries/get-number-pools.query";
import { getSchemaHashQueryOptions } from "@/entities/schema/ui/queries/get-schema-hash.query";
import { getBeforeMergeResultQueryOptions } from "@/entities/schema-changes/ui/queries/get-before-merge-result.query";
import { getSchemaChangesQueryOptions } from "@/entities/schema-changes/ui/queries/get-schema-changes.query";
import { getBranchTasksQueryOptions } from "@/entities/tasks/ui/queries/get-branch-tasks.query";
import { getTaskCountQueryOptions } from "@/entities/tasks/ui/queries/get-task-count.query";
import { isTaskRunningOnBranchQueryOptions } from "@/entities/tasks/ui/queries/is-task-running-on-branch.query";

import { passTime, useMovableClock } from "../../../tests/components/application-query-client";
import { generateNodeSchema } from "../../../tests/fake/schema";

const context = { branchName: "main", atDate: null };
const schema = generateNodeSchema({ kind: "InfraDevice" });
const repository = { id: "repository-1", repositoryId: "repository-1", branchName: "main" };
const deviceInterfaces = {
  ...context,
  objectKind: "InfraDevice",
  objectId: "device-1",
  relationshipName: "interfaces",
};

async function countRequestsWhenOpenedTwice(options: object) {
  const queryFn = vi.fn(async () => "answer");
  const open = () =>
    queryClient.query({ ...(options as { queryKey: QueryKey }), select: undefined, queryFn });
  await open();
  passTime(5);
  await open();
  return queryFn.mock.calls.length;
}

beforeEach(() => {
  useMovableClock();
});

afterEach(() => {
  queryClient.clear();
  vi.useRealTimers();
});

test.each([
  ["permissions on a kind", getObjectPermissionsQueryOptions({ ...context, kind: "InfraDevice" })],
  [
    "permissions on the kinds of a generic",
    getObjectPermissionsBySubKindQueryOptions({ ...context, kind: "CoreNode" }),
  ],
  ["global permission", hasGlobalPermissionQueryOptions("merge_branch", "user-1")],
  [
    "object details, which hold the permissions on its fields",
    getObjectQueryOptions({ ...context, objectSchema: schema, objectId: "device-1" }),
  ],
  [
    "groups of an object, which hold a permission",
    getGroupsQueryOptions({ ...context, objectKind: "InfraDevice", objectId: "device-1" }),
  ],
  [
    "comment thread, which holds a permission",
    getDiffThreadQueryOptions({ proposedChangeId: "pc-1", objectPath: "data/device-1" }),
  ],
  ["status of a branch", getBranchDetailsQueryOptions({ branchName: "main" })],
  [
    "running rebase of a branch",
    getBranchActionStateQueryOptions({
      branchName: "main",
      workflow: ["branch-rebase"],
      state: ["RUNNING"],
    }),
  ],
  ["proposed change", getProposedChangeDetailsQueryOptions({ proposedChangeId: "pc-1" })],
  [
    "actions of a proposed change",
    getProposedChangeAvailableActionsQueryOptions({ proposedChangeId: "pc-1" }),
  ],
])("requests the %s again after 5 seconds, because it decides an action", async (_, options) => {
  expect(await countRequestsWhenOpenedTwice(options)).toBe(2);
});

test.each([
  [
    "values of an object",
    getObjectForEditingQueryOptions({
      ...context,
      schema,
      objectKind: "InfraDevice",
      objectId: "device-1",
    }),
  ],
  ["values of a number pool", getNumberPoolQueryOptions({ ...context, poolId: "pool-1" })],
  ["selected sides of the conflicts", getDiffTreeInfiniteQueryOptions({ branchName: "main" })],
  ["profiles", getProfilesQueryOptions({ ...context, schema })],
  ["number pools", getNumberPoolsQueryOptions({ ...context, objectKinds: ["InfraDevice"] })],
  ["nodes of a dropdown", getRelationshipsInfiniteQueryOptions({ ...context, peer: "InfraSite" })],
  ["default parent", getDefaultParentQueryOptions({ ...context })],
  [
    "next available IP address",
    getNextIpAddressAvailableQueryOptions({ ...context, parentPrefixId: "prefix-1" }),
  ],
  [
    "next available IP prefix",
    getNextIpPrefixAvailableQueryOptions({ ...context, parentPrefixId: "prefix-1" }),
  ],
  ["preferences of the user", getEffectivePreferencesQueryOptions()],
  ["global preferences", getGlobalPreferencesQueryOptions()],
])("requests the %s again after 5 seconds, because a form starts from it", async (_, options) => {
  expect(await countRequestsWhenOpenedTwice(options)).toBe(2);
});

test.each([
  ["tasks of a branch", getBranchTasksQueryOptions({ branchName: "main", offset: 0, limit: 10 })],
  ["number of tasks", getTaskCountQueryOptions({})],
  ["running task check", isTaskRunningOnBranchQueryOptions("main")],
  ["events", getEventsQueryOptions({})],
  ["checks", getValidatorsQueryOptions({ proposedChangeId: "pc-1" })],
  ["schema hash", getSchemaHashQueryOptions(context)],
  ["schema changes", getSchemaChangesQueryOptions({ branchName: "main", scope: "BRANCH" })],
  ["merge check", getBeforeMergeResultQueryOptions({ branchName: "main" })],
  [
    "artifacts of a node",
    getObjectRelationshipsQueryOptions({
      ...deviceInterfaces,
      relationshipName: "artifacts",
      parentKind: "InfraDevice",
      parentId: "device-1",
      relationshipSchema: generateNodeSchema({ kind: "CoreArtifact" }),
    }),
  ],
  ["repository import", getRepositoryActivityQueryOptions(repository)],
  ["repository push", getRepositoryPushStateQueryOptions(repository)],
])("requests the %s again after 5 seconds, because it changes by itself", async (_, options) => {
  expect(await countRequestsWhenOpenedTwice(options)).toBe(2);
});

test.each([
  ["proposed changes", getProposedChangesInfiniteQueryOptions({ schema })],
  ["summary of a diff", getDiffSummaryQueryOptions({ branch: "main" })],
  [
    "peers of a relationship",
    getObjectRelationshipsQueryOptions({
      ...deviceInterfaces,
      parentKind: "InfraDevice",
      parentId: "device-1",
      relationshipSchema: schema,
    }),
  ],
  ["number of peers", getRelationshipCountQueryOptions(deviceInterfaces)],
  ["label of a node", getNodeLabelQueryOptions({ ...context, objectId: "1", kind: "InfraDevice" })],
  ["menu", menuQueryOptions(context)],
])("displays the %s again after 5 seconds without a request", async (_, options) => {
  expect(await countRequestsWhenOpenedTwice(options)).toBe(1);
});
