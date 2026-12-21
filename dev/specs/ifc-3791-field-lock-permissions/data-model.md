# Data model: Field lock from permissions

## Response (api layer)

`entities/nodes/object/api/get-object-from-api.ts`

- `FieldPermissionResponse`: `{ field: string; update: BranchRelativePermissionDecision }`, with the generated type,
  because `api/` does not import other entities.
- `NodeMetadataPermissionsResponse`: `{ permissions: { fields: Array<FieldPermissionResponse> } | null }`, the shape
  of `node_metadata` in [contracts/field-permissions.graphql](contracts/field-permissions.graphql).
- Each edge of the response is `{ node: NodeObjectWithMetadataResponse; node_metadata: NodeMetadataPermissionsResponse | null }`.
  `node_metadata` sits on the edge, so `NodeObjectWithMetadataResponse` does not change.

## Domain (model layer)

`entities/nodes/object/domain/model/node.ts`

- `FieldPermissions`: `{ permissions: { edit: PermissionDecisionData } | null }`. `edit` holds the `update` decision
  that Infrahub returns for the field. `permissions` is `null` when Infrahub returned no permission for the field: no
  lock (FR-004).
- `NodeAttributeWithMetadata`, `NodeRelationshipOneWithMetadata` and `NodeRelationshipManyWithMetadata` extend
  `FieldPermissions`, next to `LineageMetadata`.
- `NodeAttributeMetadata` and `NodeRelationshipMetadata` lose `is_protected`.

`entities/nodes/relationships/domain/model/relationships.ts`

- `RelationshipProperties` loses `is_protected`.

## Mapping

`entities/nodes/object/api/node.mappers.ts::mapToNodeObjectWithMetadata({ node, nodeMetadata })`

- `getObject` and `getObjectForEditing` pass the node and the `node_metadata` of its edge.
- Builds a map from field name to decision from `nodeMetadata.permissions.fields`.
- Sets `permissions` on each attribute and relationship: `{ edit }` with its decision, or `null` without an entry, without
  permissions or without `nodeMetadata`.

## Rule

`entities/permission/domain/rules/`, one file per rule (`allows-edit-in-default-branch.ts`,
`allows-edit-in-other-branches.ts`, `can-edit-field.ts`), each with its test:

Everything flows one way from the decision: two facts about branches, then one business rule.

- `allowsEditInDefaultBranch(decision)` and `allowsEditInOtherBranches(decision)`: the two facts. The "All
  permissions" rows show them, and the lock picks its sentence from them.
- `canEditField({ fieldSchema, fieldData, isDefaultBranch })`: the only rule for "can the user edit this field on
  this branch?". It takes the schema of the field, the data of the field as the object holds it, and whether the
  current branch is the default branch, and reads the `permissions.edit` of the field itself. False for a field that is
  read only in the schema. True without field data, as in a create form, or without a decision. Else the fact for the
  current branch. The forms disable a field when it returns false, and the lock shows when it returns false.

| Decision | `allowsEditInDefaultBranch` | `allowsEditInOtherBranches` | `canEditField` on the default branch | on another branch |
| --- | --- | --- | --- | --- |
| `ALLOW` | true | true | true | true |
| `ALLOW_DEFAULT` | true | false | true | false |
| `ALLOW_OTHER` | false | true | false | true |
| `DENY` | false | false | false | false |

## When the lock shows

The lock of a row shows when all of these hold:
1. The field is not read only in the schema (FR-003).
2. `permissions` is not `null` (FR-004).
3. `canEditField` returns false for the current branch (FR-001, FR-002).

## Texts (ui layer)

The title is always "Read only": it states what the user can do with the field on the current branch. The sentence
under it explains the reason, picked from the two facts: the decision allows other branches, allows the default
branch, or neither.

| The decision allows | Sentence |
| --- | --- |
| Neither (`DENY`) | You don't have permission to edit {field}. |
| Other branches only | You can edit {field} in any branch except the default branch. Switch to a branch from the branch selector to edit it. |
| The default branch only | You can edit {field} only in the default branch. Switch to it from the branch selector to edit it. |

On a merged branch, or a branch that needs a rebase, Infrahub returns `DENY` for every role. The sentence then comes
from the branch status, and the "All permissions" rows are hidden:

| Branch status | Sentence |
| --- | --- |
| `MERGED` | This branch is merged, so you can no longer edit {field} in it. |
| `NEED_REBASE` | This branch needs a rebase. Rebase it to edit {field}. |

"All permissions" rows: "Read" (always Yes), "Edit in the default branch" (`allowsEditInDefaultBranch`), "Edit in other
branches" (`allowsEditInOtherBranches`), the same on every branch. The lock button is named
"Why can't I edit {field}?".
