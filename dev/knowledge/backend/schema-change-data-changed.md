# Data Changes After a Staged Impact

> Part of: `dev/knowledge/backend/` | Related: [schema-change-staging.md](schema-change-staging.md), [schema-changes.md](schema-changes.md), [database-indexes.md](database-indexes.md)

`data_changed` of `InfrahubSchemaChangeImpact` tells whether the branch or the global branch changed
a node of a kind that a staged impact names after the impact was calculated. It is calculated at
each read and not stored, null for a `running` or `failed` impact, and false for an impact with no
record ([Fields calculated when the impact is read](schema-change-staging.md#fields-calculated-when-the-impact-is-read)).
The code is in `backend/infrahub/core/schema_change/staging/`.

`staging/impact_data_change_reader.py::StagedImpactDataChangeReader` reads the kinds that the
migration and validation records of the impact name, through `list_impact_record_kinds`, then asks
`StagedDataChangeChecker` (`staging/data_change_checker.py`) whether the impact's branch or the
global branch changed a node of one of these kinds after `calculated_at`.

## What counts as a change

- A renamed kind is read under its current name. A record names a kind as the staged schema
  change leaves it, and the nodes of the branch keep their current label until the schema change
  is applied. A kind that a `node_rename` operation renames is read under the name before the
  operation. A kind that the stored schema of the branch does not hold has no node and is left out;
  the check reads the schema through `BranchSchemaReader.refresh_registry`.
- Only the branch and the global branch are read. A branch other than the default branch does
  not read the changes of the default branch, which the validations did not read either. A node
  is of a kind when its vertex has the kind as a label, which holds for its own kind and for each
  generic that its kind inherits from. A change to a peer of another kind is not read, although a
  constraint can involve it.
- A change is an edge of the node that started after `calculated_at`: `IS_PART_OF`,
  `HAS_ATTRIBUTE` and `IS_RELATED` of the node vertex, `HAS_VALUE`, `IS_PROTECTED`,
  `HAS_SOURCE` and `HAS_OWNER` from its attributes and relationships, and `HAS_SOURCE` and
  `HAS_OWNER` from the node vertex and from its `LineageSet` vertices (`HAS_LINEAGE_SET`,
  `HAS_TARGET_LINEAGE_SET`), which hold the owners and the sources of the node and of its
  relationships (see `ownership.md`). Some changes only set `to`
  on an edge and write none: removing a relationship on the default branch ends its `IS_RELATED`
  edges, and clearing the source or the owner of an attribute, or the source of a link, ends its
  `HAS_SOURCE` or `HAS_OWNER` edge on the default branch, and on a branch when that branch wrote
  the edge (`AttributeClearNodePropertyQuery`, `RelationshipUpdatePropertyQuery`). An edge of these
  three types whose `to` is after `calculated_at` and whose `from` is not also counts.
  `test_edges_of_a_change.py` runs the checker after each kind of change, on a branch and on the
  default branch.

## The query and its plan

- `ChangedEdgeQuery`, the base of `DataChangedQuery`, starts from the range indexes on `from` of each edge type, and on `to` of the
  three types above, with one `MATCH` and one `USING INDEX SEEK` for each, because the planner
  otherwise seeks the edges that started before the time. The reads have no order, and the result
  needs none: an edge read that changed such a node is a real change, and a false result needs every
  changed edge to be read, which the second read below checks, so which edges are read decides only
  between true and null. It keeps the edges of the branches named, in a filter of its own
  so that the planner does not expand the edges of other branches. `DataChangedQuery` names the
  branch and `-global-`, maps each edge to its node
  (either end of an edge of the node vertex, or the node vertex, or the node of the attribute,
  relationship or `LineageSet` that a property edge starts from), keeps a node that has one of the kinds as a label predicate in the
  pattern, and stops at the first match.
- A start from the labels of the kinds reads the nodes of the kinds on every branch, so on a kind
  with many nodes it reads all of them before a node that a branch created, because the label index
  is ordered by the internal ID; and it expands every edge of each node, which a kind with many
  peers makes large. The start from the edges reads in proportion to what every branch wrote after
  the calculation instead.

## The edge limit

The indexes hold the edges of every branch, and no index holds `branch` and `from` together, so the
query reads the edges that every branch wrote after the calculation. It reads at most
`SCHEMA_CHANGE_STAGED_DATA_CHANGE_EDGE_LIMIT` edges, whatever their branch and their kind. When none
of them changed a node of the kinds and more edges changed after the calculation, `data_changed` is
null: when no edge matched, the query reads the edges again, up to one more than the limit, to tell;
that read does not map the edges, and took about half the time of the first one in the benchmark.
The limit bounds each read: one check reads at most twice the limit plus one edges from the
indexes, and each edge of the first read leads to at most two nodes.

## Data changes after a pre-merge result

`data_changed` of a `BEFORE_MERGE` result is true when the source branch or the default branch
changed branch-aware data of any kind after `calculated_at`
(`before_merge/data_change_reader.py::BeforeMergeDataChangeReader`). The merge reads the data of
both branches, and its validations are not limited to the kinds that a schema change names, so
no kind is left out.

- `BranchAwareDataChangedQuery` reuses the edge reads and the edge limit of `ChangedEdgeQuery`,
  names the source branch and the default branch, and keeps an edge when one of its ends has
  `branch_support` set to `aware`, the condition that the count of changes of a diff update uses.
- Branch-agnostic data is written on `-global-` and branch-local data is not branch-aware, so
  neither sets it. The proposed change pipeline writes its validators and checks, which are
  branch-agnostic, and its artifacts, which are branch-local, after it requests the calculation.
  Reading either would set `data_changed` on every result that the pipeline requested.
- A schema load writes branch-aware schema nodes, so it sets `data_changed` together with
  `out_of_date`.
- `calculated_at` of a completed result is the end time of the diff that the calculation updated,
  and the calculation reads the schema changes and the schemas of both branches at that time. A change
  written while the diff update runs is not in the diff, so the result does not cover it. It is after
  `calculated_at`, so it sets `data_changed`. A reading at the current time would leave such a change
  out of both.
