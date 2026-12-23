# Owners and Sources in GraphQL

> Part of: `dev/knowledge/backend/` | Related: [Owners and Sources of Nodes](ownership.md)

How a mutation gives the owners and the sources of a node, and how the GraphQL API reads and filters them. The
storage, the writes and the resolution of the owners are in [Owners and Sources of Nodes](ownership.md).

## Inputs

The `owners` and the `sources` that the input of a mutation gives next to the value of an attribute go through
`OwnerInputParser` (`core/ownership/input.py`) and `OwnershipWriter`. The parser reads `sources: []` as no source and
refuses `sources: null`. It refuses a `target_field_owners` entry only when an earlier `target_field_owners` entry
names the same attribute or relationship, because a profile or an object template gives these owners to another
holder. On an update, the parser does not check an ID that the holder already stores (`GivenOwners.stored_ids`), so a
client can send back the deleted owners or sources that it read. After the write of the owners or the sources of an
attribute, `OwnershipWriter` sets the `owner` or the `source` property of the attribute in memory, because the
response of the mutation reads them there.

Each relationship input is an object: `peer` (cardinality one) or `peers` (cardinality many), `owners` and `sources`
(`graphql/types/relationship_input.py`). The `ranges` of `CoreNumberPool` take the same object, with the ranges in
`peers`. Before a create, an update or an upsert runs, `read_relationship_inputs`
(`graphql/mutations/relationship_input.py`) puts the peers in place of each object, so the rest of the mutation reads
the peers as before. A relationship input that leaves out its peers changes no peer, so the function removes the
relationship from the input. The function moves the `owners` and the `sources` of each relationship to `node_metadata`, under `RELATIONSHIP_LISTS_KEY`,
where the parser reads them. The GraphQL input has no such key. The function refuses a null relationship input,
`peers: null`, and a peer that gives a link owner (`_relation__owner`). `peer: null` removes the peer, and `peers: []`
removes all peers. A removal of the peers keeps the owners and the sources of the relationship.

A profile or an object template gives sources with `target_sources` and `target_field_sources` in `node_metadata`
(`_given_target_sources`). The parser refuses them on another kind. `null` and `[]` give no source. A
`target_field_sources` entry must name an attribute or a relationship that the profile or the template sets, and it
can name a field only once. How the nodes take these sources is in
[Sources that Profiles and Object Templates Give](ownership-given-sources.md).

## Input Checks

- An owner is an account or an account group (`OWNER_KINDS` in `core/ownership/input.py`). A repository is refused.
- A source in a `sources` input, of a node, of an attribute or of a relationship, is an account, an account group, a repository, a
  resource pool, a profile or an object template (`NODE_SOURCE_RULE`). The deprecated `source` property of an
  attribute can be a node of any kind, but it must be active (`SOURCE_RULE`).
- A profile in the `sources` of an attribute also marks its value as set by that profile: the read of the node takes
  any active source edge to a profile as that mark (`is_from_profile`). A list of the node that holds a profile
  belongs to that profile, so the next apply of the profiles replaces it. So the create and the update refuse a
  `sources` list of an attribute, of a relationship or of the node that holds a profile, unless the list is the list
  that this profile gives in the same write: its given sources and itself (`check_sent_sources` in
  `profiles/node_applier.py`). For an attribute, that profile must set the value. For a relationship, that profile
  must set the peers. For the node, it must be the profile of highest priority that gives sources to the node. The
  error is a `ValidationError` at `<attribute>.sources`, at `<relationship>.sources` or at `node_metadata.sources`. To
  find a profile among the IDs that are not a profile which gives a list in this write, the check reads their labels
  with one query. A list without a profile stays: for an attribute, it takes the value over from the profile. The
  deprecated `source` input has no such check: a profile there marks the value, and if no profile of the node sets
  the attribute, the profile applier of the next update resets the value to its default.
- `target_sources` and `target_field_sources` refuse a profile (`GIVEN_SOURCE_RULE`). A given profile in the list of
  an attribute would mark its value as set by a profile that does not set it.
- The create and the update of a node check the `owner` property of each attribute before the first write
  (`check_field_owner_kinds`), so a refused owner leaves the node unchanged also outside a transaction. The update
  also checks the `source` property of each attribute before the first write. The update checks only an owner or a
  source that the database does not hold yet, so a node that was deleted later does not stop the update. An owner of
  another kind, or an owner or a source that is not an active node, raises `ValidationError` with the path of the
  attribute, for example `color.owner` or `name.source`. The save of one attribute checks its own new owner or
  source too. The create of a node does not check a source on the branch of the request.
- An owner or a source of a holder that writes on the global branch (`HolderKey.is_branch_agnostic`) must be a node
  that the branch of the request and the default branch both hold. The write query finds the node on the branch of
  the request, and the global edge is visible on all branches. On another branch, the input parser, the update check
  and the save of one attribute read the node on the default branch too. A node that only the branch holds raises
  `ValidationError` with "not found on the default branch". For a source that a profile sets, the error starts with
  "Profile" (`PROFILE_SOURCE_RULE`): the update and the profile refresh on the branch fail until the default branch
  holds the profile. `NodeProfilesApplier.apply_profiles` reads on the default branch the profile of each list that
  it plans for a holder that writes on the global branch, before any write, with `PROFILE_SOURCE_RULE` at the path
  `<field>.sources` or `node_metadata.sources`. It does not read the given sources there, because the write of the
  profile checks them. A create checks the deprecated `source` and these lists only for a branch-agnostic node,
  because the default branch does not see a new branch-aware node. An update checks them also when only the branch
  holds the node, so a node that a branch creates with a profile that only the branch holds cannot take a new list
  of that profile on the branch.
- On a branch, the write of a profile reads on the default branch the `target_sources` and the
  `target_field_sources` that a node of the profile writes on the global branch: the sources of a field that is
  branch-agnostic on the kind of the nodes, and all the given sources when that kind is branch-agnostic. For a
  profile of a generic, the kind of the nodes is each kind that implements the generic. A node that the default
  branch holds can take the profile, so a source that only the branch holds raises `ValidationError` with "not found
  on the default branch". The write of an object template has no such check, because only a new node takes the
  given sources of a template.
- A link has no owner. A create, an update or an upsert of a node refuses a peer input that gives
  `_relation__owner`, with an error that points to `owners` on the relationship input. `RelationshipAdd` and
  `RelationshipRemove` accept the value and do not store it. The GraphQL schema marks `_relation__owner` and `properties { owner }` of a
  link as deprecated, and `properties { owner }` is always null.

## Reads

A branch and a repository branch status have no owners and no sources. Their edges keep the `InfrahubNodeMetadata`
type of the nodes (`STATIC_EDGES_WITH_NODE_METADATA` in `graphql/manager.py`), because a released schema gives it to
them. So on these edges, `ownership`, `target_ownership`, `target_field_ownership` and `target_field_sources` are
always null, and `sources` and `target_sources` are always empty.

The GraphQL `ownership` field of an attribute and of a relationship reads the owners of the field with one data loader
for the request (`graphql/resolvers/ownership.py`). A relationship of cardinality many gives each edge the reference of
the node that holds its link. Without `include_descendants`, that node is the node of the field, so the owners are read
once for the field. With `include_descendants`, the owners are read for each node that holds a link. The relationship
resolver starts the read of the owners of the field before it awaits a count or a read of the peers, so the fields of
all the parent nodes share one batch. With `include_descendants`, it starts this read early only when the query selects
`ownership` on the field, because the edges of the descendants hold other keys. A relationship of cardinality one that
asks only for `ownership` and `sources` reads no peer. The `ancestors` and `descendants` fields of a hierarchical
node share their GraphQL types with `children`, but they are not relationships and have no owners, so their
`ownership` is always null.

The GraphQL `sources` field of a node, of an attribute and of a relationship reads the stored sources with one data
loader for the request (`StoredOwnershipLoader`). The loader reads the attributes only for the `sources` of an
attribute. A field without sources, and `ancestors` and `descendants`, give an empty list. The relationship
resolvers start the read of the sources of the field early with the same rules as for `ownership`.

`target_sources` and `target_field_sources(fields:)` of a profile or an object template read the sources that it
gives with the same loader. On another kind, `target_sources` is empty and `target_field_sources` is null. `fields`
refuses a name that is not an attribute or a relationship of the nodes, with an error that names it.

The `sources` of an attribute that a number pool tracks start with the pool, as the deprecated `source` does. The pool
is not a stored source: the read of the node gives it from the `IS_RESERVED` edge of the pool
(`MetadataOptions.TRACKING_POOL`), which a selection of `source` or `sources` on the attribute asks for. The
`<attribute>__source__id` filter, the diff and the `<attribute>__sources` entries of the activity log read only the
stored sources, so they do not show the pool. A client that writes back the `sources` it read stores the pool as a
source. The pool code does not clear that source, so it stays after the pool releases the number. While the pool
tracks the value, `sources` lists it once.

The read of the `owner` property (`NodeListGetAttributeQuery`) gives the own owner of the attribute when it has
exactly one. It gives nothing when the attribute has several owners, no owner, or a copy from an object template: a
copy reads as inherit, so it is not an own owner. The read of the `source` property gives the source of the
attribute when it has exactly one, and nothing when it has several sources or none.

## List Filters

`NodeGetListQuery` applies three filters before the pagination, so the count and the pages agree:

| Filter | Built by | Start of the Cypher |
|---|---|---|
| `node_metadata__owners__ids` | `OwnerFilter` (`core/ownership/filter.py`) | The given owners, then down to the nodes that inherit from them |
| `node_metadata__owners__isnull` | `OwnerFilter` | Every node that takes a live owner. With `true`, the nodes of the kind that are not in that set, read from the given IDs or sources when the list also has one of these filters |
| `node_metadata__sources__ids` | `SourceFilter` (`core/ownership/sources.py`) | The given sources, or the nodes that the owner filter bound |

- A list query with one of these filters has no index start and no `USING SCAN` hint, because the filter binds the
  nodes first.
- `OwnerFilter` gives each node the answer of the resolver: the same parent for each kind, the same depth limit and
  the same order of profiles.
- A deleted owner does not count: the owner filter needs an active `IS_PART_OF` edge of the owner. A deleted source
  counts: the source filter checks only the source edge, as the `sources` field lists a deleted source with
  `is_deleted: true`.

## Activity Log

- An event stores the owners of an attribute as the `owner` or the `owners` property of the attribute, and its
  sources as the `source` or the `sources` property, in its payload only. The activity log query
  (`graphql/queries/event.py`) adds one `<attribute>__owners` entry to `attributes` for an owner property, and one
  `<attribute>__sources` entry for a source property, with the display labels. It reads the single ID of the `owner`
  or the `source` property as a list of one node. An event from before owner lists also holds these single
  properties. An automation trigger cannot match these entries, because the event has no related resource for them.
- The activity log reads the display labels of the owners and the sources on the branch of each event, with one read for
  each branch. It reads them only when the query selects the `attributes` of the events. A source can exist on one
  branch only. A global event, or an event of a deleted branch, reads them on the branch of the request.

## Key Files

| File | Content |
|---|---|
| `core/ownership/input.py` | `OwnerInputParser`: the owners and the sources that a mutation gives, and their checks |
| `graphql/types/relationship_input.py` | The relationship input objects: `peer` or `peers`, `owners` and `sources` |
| `graphql/mutations/relationship_input.py` | `read_relationship_inputs`: the peers in place of each relationship object |
| `core/ownership/filter.py` | `OwnerFilter`: the owner filters of a list query |
| `core/ownership/sources.py` | `SourceFilter`: the source filter of a list query |
| `graphql/resolvers/ownership.py` | The data loaders of `ownership` and `sources` |
| `graphql/queries/event.py` | The owner and source entries of the activity log |
