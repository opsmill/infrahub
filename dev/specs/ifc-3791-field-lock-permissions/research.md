# Research: Field lock from permissions

## R1. Where the field decisions come from

**Decision**: Ask for `node_metadata { permissions { fields { field update } } }` on each edge of the request of the
details page, next to `node`, without the `fields` argument, so Infrahub returns one entry for each attribute and relationship of the node
([contracts/field-permissions.graphql](contracts/field-permissions.graphql)).

**Rationale**: #11922 adds `InfrahubNodeMetadata.permissions` of type `InfrahubNodePermissions`. Its `fields` list
holds an `InfrahubFieldPermission` (`field: String!`, `update: BranchRelativePermissionDecision!`) for each field. The
schema and the generated types of this branch already have them, because the branch sits on #11922.
`node_metadata` belongs to the edge type (for example `EdgedInfraDevice { node, node_metadata }`), not to the node,
as in the request of the node popover (`get-node-metadata-from-api.ts`).

**Alternatives considered**:
- The attribute field `permissions { update_value }`, which the Edit form asked for before this feature: it does not
  exist on relationships, and the user chose the decisions of #11922.
- `InfrahubNodePermissions.update`, the decision for the whole node: it cannot tell a field owned by another team
  from the rest of the node.

## R2. Which request carries them

**Decision**: Add the selection to `entities/nodes/object/api/get-object-from-api.ts::getObjectQuery`, the request
of `useGetObject`.

**Rationale**: The header and the body of the details page both call `useGetObject` with the same key, so they share
one request. A query of its own for the Details card would add a request (SC-004) and go against the decision to
load the permissions with the page (FR-009).

**Alternatives considered**: A query for the Details card only: one more request for each page. Rejected in the
grilling.

**Consequence**: About 20 screens use `useGetObject`. Each of them now also receives the field decisions, in the
same request, and ignores them.

**Edit form**: `get-object-for-editing-from-api.ts` selects the same `node_metadata` on its edge, in place of the
attribute field `permissions { update_value }`, and `getObjectForEditing` passes it to the mapper. The forms and the
lock read one decision for each field, relationships included, and `null` means only that Infrahub sent no decision
for the field.

## R3. Where each decision lives after mapping

**Decision**: On each field. `getObject` passes the node and the `node_metadata` of its edge to
`mapToNodeObjectWithMetadata`, which copies the `update` decision of each field onto that field as
`permissions.edit`. A field without an entry gets `permissions: null`, and so does every field when there is no
`node_metadata`.

**Rationale**: Chosen by the user (option A). The node type is a record of fields, so the decisions cannot sit next to them without
breaking the type, as #12110 found. The fields already carry their owners and sources in the same way.

**Alternatives considered**:
- Return `{ node, fieldPermissions }` from `getObject`: every caller of `useGetObject` changes.
- A separate query: one more request (R2).

**Naming**: `permissions.edit`, following the shape of the request (`node_metadata.permissions.fields`), with
"edit", the word of the lock and of `canEditField`. `permissions` is `null`, rather than `edit`, when Infrahub
returned no permission for the field, so `edit` always holds a decision.

## R4. When a field can be edited

**Decision**: A pure rule in `entities/permission/domain/rules/`, taking the schema of the field, the data of the
field and whether the current branch is the default branch, and reading the decision from the field data: `canEditField` is the only answer to "can the user edit this field on this branch?", for the
forms and the lock. It is built on two facts, whether the decision allows editing in the default branch and in other
branches; the "All permissions" rows show these facts and the lock picks its sentence from them. It replaces
`isFieldDisabled` and its own `switch`. A separate rule returning the reason was tried and removed, because it
answered the same question as `canEditField` in another shape.

| Decision | On the default branch | On another branch |
| --- | --- | --- |
| `ALLOW` | Can edit | Can edit |
| `ALLOW_DEFAULT` | Can edit | Only in the default branch |
| `ALLOW_OTHER` | Only in a branch | Can edit |
| `DENY` | Denied | Denied |

**Rationale**: This is `resolveAccess` of the prototype (`pages/proto/read-only-access/access.ts` on
`bab-proto-lineage-filters`). It belongs to the permission entity because it reads only a permission decision and the
branch. The labels and sentences stay in the UI.

**Alternatives considered**: `entities/permission/domain/rules/get-permission.ts::getPermission` turns kind
decisions into `{ isAllowed, message }` for the page actions. Its messages say "this object" and do not give the
reason as a value, so the "All permissions" rows could not use it.

## R5. Where the lock sits

**Decision**: A new component in `entities/nodes/object/ui/metadata/`, rendered by each row before the info button:
the attribute row, the relationship row with one peer, and the relationship row with several peers. It takes the
schema of the field and its decision, and renders nothing when there is no lock. `FieldMetadata` stops rendering the lock.

**Rationale**:
- Today the lock sits in `FieldMetadata`. The relationship row with several peers does not render `FieldMetadata`,
  and the relationship row with one peer renders it only when the row has a peer. Keeping the lock there would leave
  these rows without a lock.
- The prototype renders the lock in each row, between the value and the info button.

## R6. The popover

**Decision**: Port the variant "Reason, then all permissions" of the prototype:
- the lock button, with `@infrahub/ui` `PopoverTrigger`, `Button` and `Popover`, as `FieldMetadataPopover` does
- the label and the sentence for each reason (FR-007)
- an "All permissions" button that shows or hides three Yes/No rows (FR-008), with a React Aria `Disclosure`, as
  `MetadataRow` does for its rows

**Rationale**: The button opens the popover with a mouse, the keyboard or a touch screen (FR-006). The user rejected
a tooltip for these reasons in the prototype rounds. The lock is not wrapped in `HoverReveal`: it stays visible, so
users see which fields they cannot edit before hovering.

## R7. Removing the protected flag

**Decision**: Remove every read and write of `is_protected` and `_relation__is_protected` in the same pull request:

| Where | What changes |
| --- | --- |
| `shared/api/graphql/utils.ts::addAttributesToRequest`, `::addRelationshipsToRequest` | No longer select `is_protected` |
| `entities/nodes/relationships/api/get-relationship-properties-from-api.ts` | No longer selects `is_protected` |
| `entities/nodes/object/domain/model/node.ts::NodeAttributeMetadata`, `::NodeRelationshipMetadata`, `entities/nodes/relationships/domain/model/relationships.ts::RelationshipProperties` | Lose `is_protected` |
| `entities/nodes/object/ui/metadata/relationship-properties-list.tsx`, `entities/nodes/relationships/ui/relationship-properties.tsx` | Lose the "Is protected" row |
| `entities/nodes/object/ui/metadata/field-metadata-form.tsx` | Loses the "is protected" checkbox |
| `shared/components/form/utils/isFieldDisabled.ts::isFieldDisabled` | Loses the fallback "protected and owned by another user", and its `isProtected`, `owner` and `auth` parameters |
| `shared/components/form/utils/getFormFieldFromAttribute.ts`, `getFormFieldFromRelationship.ts` | Stop passing them |
| `shared/components/form/utils/getFormFieldsFromSchema.ts`, `node-form.tsx`, `core-file-form.tsx`, `entities/repository/ui/repository-form.tsx` | Stop reading and passing `auth`, whose only reader was the fallback |
| `entities/nodes/object/ui/object-edit/form-field-types.ts`, `shared/components/inputs/date-picker.tsx` | Lose the unused `isProtected` prop |
| The three IPAM create forms that build a placeholder object | Lose `is_protected` |

**Rationale**: Decided in the grilling. The flag is deprecated, and owners replace it.

**Consequences found**:
- `tests/e2e/objects/test_object_metadata.py` and
  `tests/e2e/tutorial/tutorials/test_tutorial_2_data_lineage_and_metadata.py` check and click the "is protected"
  checkbox, so they change.
- The public documentation describes the protected flag, in `docs/docs/tutorials/getting-started/lineage-information.mdx`
  and `docs/docs/objects/metadata.mdx`. The external documentation of the feature is a separate pull request (#12112
  names it IFC-3630), so this pull request leaves `docs/` unchanged.

## R8. Tests

**Decision**:
- Unit test of the rule of R4, for each decision on each branch.
- Mapper test: decisions copied onto their fields, `null` without an entry, without permissions and without
  `nodeMetadata`.
- Request test: the request of `getObjectFromApi` selects the field permissions.
- Component tests of the lock: shown or not for each decision and branch, none on a read-only field or without a
  decision, the label and sentence of each reason, the "All permissions" rows, and the accessible
  name.
- Row tests: the protected-flag cases of `object-attribute-row.test.tsx` and `object-relationship-row.test.tsx`
  become decision cases. The relationship row with several peers and the relationship row with one peer and no peer
  show the lock.
- `isFieldDisabled` and its test are removed; the `canEditField` cases sit with the other permission rule tests.
- End to end: the two tests of R7 drop the checkbox steps. A new test in `tests/e2e/objects/test_object_metadata.py`
  opens the details page of a device as the read-only user (`read_only_page`), opens the lock of a field, and reads
  "Read only" and the sentence.

**Rationale**: Each layer gets the test the frontend guides ask for. The read-only user exists in the end-to-end
fixtures, and in Infrahub Community the decisions of a role that cannot edit the kind are `DENY`.
