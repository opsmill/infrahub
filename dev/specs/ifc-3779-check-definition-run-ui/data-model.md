# Data model: Run user-defined checks from the UI

No backend data changes. This file lists the front-end view models and where their data comes from.

## NodeTargetingDefinition (`entities/groups/domain/model/node-targeting-definition.ts`)

Renamed from `NodeGeneratorDefinition`. One definition that targets a group holding nodes of the node's kind.

| Field | Type | Source |
|---|---|---|
| `id` | string | definition ID |
| `label` | string | definition display label |
| `groupId` | string | `targets.node.id` |
| `groupLabel` | string | `targets.node.display_label` |
| `isMember` | boolean | `targets.node.members(ids: [nodeId]).count > 0` |

Rules (`selectDefinitionsTargetingNode`): a definition without `targets` is dropped (global checks, FR-009); a
definition is kept when its group holds at least one node of the node's kind, read from the per-group kind count.

Built by `entities/groups/domain/use-cases/filter-definitions-targeting-node.ts::filterDefinitionsTargetingNode`
from the definitions that each entity's own use case reads: `getNodeCheckDefinitions`
(`GetCheckDefinitionsTargetingNode`) and `getNodeGeneratorDefinitions` (`GetGeneratorDefinitionsForNode`). The
query keys of both end in one `{ nodeId, nodeKind }` object.

## CheckDefinitionRunInput (`entities/checks/domain/use-cases/run-check-definition.ts`)

| Field | Type | Notes |
|---|---|---|
| `checkDefinitionId` | string | ID of the check definition |
| `targetNodeIds` | string[] or undefined | omitted for "All targets" and for a global check |

Sent as `CoreCheckDefinitionRun(data: {id, nodes}, wait_until_completion: false)`. Result: `{ taskId }`. The use case
raises the backend's message on a GraphQL error, and an error when no task ID comes back.

## CheckRunPermission (`entities/checks/domain/rules/can-run-check-definitions.ts`)

Input:

| Field | Type |
|---|---|
| `isAuthenticated` | boolean |
| `hasCheckInstanceKind` | boolean, whether the schema of the branch has `CoreCheckInstance`, or undefined while the schema loads |
| `create`, `update` | permission decision on `CoreCheckInstance` for the branch (`{ isAllowed, message?, reason? }`, where `reason` is the stored decision `DENY`, `ALLOW_DEFAULT` or `ALLOW_OTHER`), or undefined while loading |
| `isDefaultBranch` | boolean |
| `hasEditDefaultBranch` | boolean or undefined while loading |

Output: `{ isAllowed: boolean, message?: string }`. Denied, in this order:

1. Signed out.
2. Schema not loaded yet ("Loading permissions..."), or no `CoreCheckInstance` kind in the schema of the branch:
   "Rebase this branch to bring it up to date with the default branch, then run checks."
3. Create or update not loaded yet, or denied. A denial shows the message for its `reason`:
   - `DENY`: "You need permission to create and update Check Instance objects to run checks"
   - `ALLOW_DEFAULT`: "Switch to the default branch to run checks"
   - `ALLOW_OTHER`: "Switch to a branch other than the default branch to run checks"
   - no `reason`, such as on a merged branch: the decision's message
4. Default branch without `edit_default_branch`.

A failed permission request reads as allowed only when no result was loaded before; a loaded result is kept when a
later request fails (research R5). The backend's refusal is then shown in the error notification.

## RunScope labels (`entities/diff/ui/checks/checks-text.ts`)

A map from validator kind (and the repository tests check type) to the label, description and notification text of
its run action; see [research.md R6](./research.md) and [contracts/ui-actions.md](./contracts/ui-actions.md).

## Workflow labels (`entities/tasks/domain/model/workflow-labels.ts`)

| Workflow | Label |
|---|---|
| `request-check-definition-run` | Checks |
| `trigger-check-definition-run` | Checks |
| `user-check-definition-validation` | Checks |
| `git-repository-run-user-check` (runs a check for one member; had no label before) | Checks |
| `git-repository-trigger-user-checks` (removed by #12068) | Checks (kept) |
| `git-repository-user-checks-definition-trigger` (removed by #12068) | Checks (kept) |
