# Sources that Profiles and Object Templates Give

> Part of: `dev/knowledge/backend/` | Related: [Owners and Sources of Nodes](ownership.md), [Owners and Sources in GraphQL](ownership-graphql.md), [Object Templates](templates.md)

A profile or an object template can give sources to its nodes, to their attributes and to their relationships. A
holder that takes them holds the given sources and the profile or the template. A list of sources has no order. This
page says where Infrahub stores the given sources and when a node takes them. The inputs and the reads are in
[Owners and Sources in GraphQL](ownership-graphql.md).

## Storage

- The given sources are `HAS_SOURCE` edges from the `TARGET_SET` vertices of the profile or the template, the same
  `LineageSet` vertices as the given owners (see [Holders](ownership.md#holders)). `NODE_TARGET_SOURCES_HOLDER` holds
  the sources for the node. A holder with `attribute`, or with `identifier` and `direction`, holds the sources for one
  field.
- A node takes the given owners and the given sources in two different ways. The resolver reads the given owners of
  a profile through the profile at each read, and a node created from a template gets a copy of the given owners of
  the template. The given sources are written to each node as its own list. So a change of the given sources reaches
  a node only through a write of that node.
- A list of sources has no template mark (`HAS_OWNER_SOURCE`), because the template in the list shows where the list
  comes from. A write of sources takes no `template_id`.
- The diff, the merge and the rebase treat these edges as the given owners. The reserved names are in
  [Diff Conflicts](diff-conflicts.md).

## Profiles

`NodeProfilesApplier.apply_profiles` (`profiles/node_applier.py`) plans the lists of a node. The write stores them
after the save of the node, because a new node has no vertex before the save. The applier reads the given sources
with one more query for the profiles that it did not read before.

| Holder | List when a profile sets its value or peers | When the profile gives no source to it |
|---|---|---|
| Attribute | The given sources of the profile that wins the value, and that profile | The profile alone, as the single `source` |
| Relationship | The given sources and the profile | No list. Each link keeps the profile as its `source` |
| Node | The given sources of the profile of highest priority that gives node sources, and that profile | No change |

- The applier compares the whole planned list with the stored list, not the single `source`.
- The node takes a planned list when its list holds a profile, so a list that a user set stays.
- A node without source takes the planned list only at its create, at the profile refresh, and at a write that
  changes its profiles. A write that sends the profiles that the node already has, such as an upsert, does not change
  them. "No source" stores no edge, so a node that a user cleared with `[]` or `null` and a node that
  never had a list look the same. A plain update keeps both without source. The next refresh of its profiles, or the
  next change of its profiles, gives the list back.
- A list goes away with its value or its peers: when a user changes them, or when no profile of the node sets them.
  The clear of the `source` property closes the list of an attribute.
- The applier clears the list of a relationship or of the node that a profile no longer gives only when the write
  checks the sources: the profile refresh, and a write that changes the profiles of the node. A write that changes
  the profiles, and the `InfrahubProfilesRefresh` mutation, read the labels of the stored IDs, so they find a profile
  that the node lost before. When a change of a profile starts the batch refresh, the refresh gets the ID of that
  profile (`profile_id` of `objects-profiles-refresh-multiple`). So it clears the lists of that profile on the nodes
  that the profile dropped, also when the profile is deleted.
- A `sources` list that a user sends for an attribute, for a relationship or for the node must not hold a profile,
  unless it is the list of that profile.
  The check is in [Owners and Sources in GraphQL](ownership-graphql.md#input-checks).
- A node writes the list of a branch-agnostic field on the global branch. So on a branch, the write of a profile
  refuses a given source of such a field that the default branch does not hold, and the applier checks only the
  profile on the default branch. A given source that the default branch deleted stays in the list on all branches.
  The checks are in [Owners and Sources in GraphQL](ownership-graphql.md#input-checks).

The refresh trigger of a profile (`get_profile_trigger_fields` in `profiles/gather.py`) matches the reserved names of
the given sources, because the changelog of the profile records a change of these lists under them. So a change of
the given sources refreshes the nodes of the profile, as a change of a value does. A merge or a rebase that changes
the given sources refreshes all the nodes of the profile (`find_replayed_profiles` in `profiles/replay.py`), because
the filter that leaves out the nodes which hold the value of the profile cannot read a list of sources. The given
owners need no refresh, because the resolver reads them through the profile.

## Object Templates

At the creation of a node from a template, `copy_template_owners` and `create_component` (`core/node/create.py`)
write the lists after the save:

- The node gets the list when the template gives node sources.
- An attribute whose value the template copies gets the given sources and the template. When the template gives
  no source to it, the attribute keeps the template as its single `source`.
- A relationship whose peers the template copies gets the list only when the template gives sources to it.
- A holder that the create set keeps its sources: a user list, a user value or user peers, or the list of a profile
  of the node. The copy finds this case when the stored list differs from the source that the copy of the value
  wrote. So a profile of the node does not replace the list of a value that the template copied.
- An attribute of the template whose value comes from a profile of the template takes the list of that profile, also
  when the profile gives no source. The node takes the profiles of the template unless the create sets its own, and
  that profile gives the list.
- A component gets the same lists from its subtemplate, and the lists that the profiles of its subtemplate give.
- A field that the kind no longer has gets nothing.
- A later change of the template does not reach the nodes that it created.
