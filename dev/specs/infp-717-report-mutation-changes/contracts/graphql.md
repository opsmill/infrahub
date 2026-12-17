# GraphQL Contract

All additions are new fields on existing payloads, plus one enum and one type. The whole contract lands in one Infrahub pull request (research R5). `schema/schema.graphql` and the frontend generated types are regenerated in it.

```graphql
enum InfrahubNodeMutationAction {
  CREATED
  UPDATED
  DELETED
  UNCHANGED
}

type InfrahubAffectedNode {
  id: String!
  kind: String!
  action: InfrahubNodeMutationAction!   # CREATED, UPDATED or DELETED
  display_label: String                 # null when the changelog holds the placeholder n/a, or when only a group membership event names the node and it is not the requested node
  hfid: [String!]                       # null when the changelog holds no HFID, or when only a group membership event names the node and it is not the requested node
}
```

## Payload fields

`<Kind>` stands for every node kind, profile kind and template kind that has the mutation today. For `<Kind>Update` it also stands for every generic kind with at least one attribute or relationship, because the same payload generator builds the generic update mutation.

| Payload | `action: InfrahubNodeMutationAction` | `affected_nodes: [InfrahubAffectedNode!]!` |
|---------|--------------------------------------|--------------------------------------------|
| `<Kind>Create` | always CREATED | yes |
| `<Kind>Update` | UPDATED or UNCHANGED | yes |
| `<Kind>Upsert` | CREATED, UPDATED or UNCHANGED | yes |
| `<Kind>Delete` | no field | yes |
| `RelationshipAdd` | UPDATED or UNCHANGED | yes |
| `RelationshipRemove` | UPDATED or UNCHANGED | yes |
| `UpdateDisplayLabel`, `UpdateHFID`, `UpdateComputedAttribute` | UPDATED or UNCHANGED | no field |

## Empty `affected_nodes`

`affected_nodes` is never null. It is `[]` in two cases:

- the request built its events and changed no node, for example an update that sends values the node already holds;
- the request built no events. This happens only for internal code that runs a mutation without an account session; API and SDK requests always have one.

## Order and size

- The order follows the order in which Infrahub builds the events. The documentation promises no order.
- No size limit and no pagination.

## Unchanged

- A request that does not select the new fields gets today's response.
- The server sets `action` and builds `affected_nodes` only when the request selects them.
- `ok` and `object` are unchanged.
- `RecomputeComputedAttribute` and IP pool allocation get no new field.
