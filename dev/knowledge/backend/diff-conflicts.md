# Diff Conflict Resolvability

> Part of: `dev/knowledge/backend/` | Related: [merge-recompute.md](merge-recompute.md), [branch-status.md](branch-status.md)

`EnrichedDiffConflict.resolvable` means one thing: a merge can apply a selection. It is `False` only
on a node-level conflict where one side deleted the node (set in
`backend/infrahub/core/diff/conflicts_enricher.py`); attribute, relationship-property and
cardinality-one peer conflicts keep the default `True`, because a merge can apply either side. The
`ResolveDiffConflict` mutation refuses `resolvable=False`; other conflicts are resolved through the
mutation.

A rebase answers a narrower question. It keeps the branch's edge for every conflicting field, so the
only conflict it lets through is an attribute-level one whose default-branch side is not a removal,
resolved in favor of the branch. Such a conflict resolved the other way must be resolved in favor of
the branch first; every other conflict — an attribute the default branch removed, node-level,
relationship, cardinality-one peer — blocks the rebase until the data is updated so both branches
agree. A removed attribute leaves the branch's value edge hanging from nothing, which is why a
resolution in favor of the branch cannot save it. A conflict on an owner list or a source list is
attribute-level in the diff, so the same rule applies to it. These lists are the owners of a node
(`node_metadata__owners`), of an attribute (the `HAS_OWNER` property of the attribute) and of a
relationship field, the owners and the sources that a profile or an object template gives, and the
sources of a node (`node_metadata__sources`), of an attribute (the `HAS_SOURCE` property of the
attribute) and of a relationship (`<relationship>__sources`). Each list is a set of edges, so after
the rebase the branch would also read the owners or the sources that the default branch added. So,
before it moves the edges of the branch, the rebase reads the list that the branch stores for each
of these conflicts, with the mark of a copy from an object template. That read counts every
conflict of the diff as resolved in favor of the branch, whatever selection the diff stores then
(`DiffOwnerListResolutionReader` in `backend/infrahub/core/rebase/owner_list_resolution_reader.py`):
the gate accepted each conflict with that selection, and a selection that a user saves after the
gate read it must not change the lists that the rebase keeps. In the transaction that moves
the `branched_from` of the branch, it writes that list again on the branch, which hides the other
owners on the branch (`BranchedFromMover` in `backend/infrahub/core/rebase/branched_from_mover.py`).
The gate is the explicit check of `RebaseConflictGate`
(`backend/infrahub/core/rebase/conflict_gate.py`) — do not reuse `resolvable` as "rebasable". It
runs after the plan of the schema changes, so a conflict on a schema property that has no selection
is refused first, by the planner ([The checks before the first
write](schema-change-rebase.md#the-checks-before-the-first-write)).

A merge can apply either side of a conflict on a list of owners or of sources, for each holder: a
node, an attribute, or the set of a relationship or of a profile or object template target. In favor of
the default branch, it skips the owner edges of the holder. In favor of the branch, it merges each
owner edge and then gives the holder the list of owners of the branch (`OwnerDiffResolution` in
`backend/infrahub/core/diff/merger/exclusion_plan.py`), because the owners that only the default
branch added would stay otherwise. The default branch can delete the node after the last diff
update, so the merge skips the list of a node that is not active, and logs a warning.

The diff reads the owners and the sources of an attribute as lists, like the owners of a node: the
queries that list the changes of the diff do not read the `HAS_OWNER` edges of attributes,
`DiffQueryParser` skips the `HAS_SOURCE` paths of attributes, and `OwnershipDiffer` adds one
`HAS_OWNER` property and one `HAS_SOURCE` property with the whole list to the attribute. A
relationship link has no owner, and its `HAS_SOURCE` property keeps one peer ID. `DiffCalculator`
reads the owner changes of the branch before the queries of the default branch, and adds each
changed node to their scope. So a node that the default branch deletes gives a node conflict, also
when the branch changed only its owners or sources. `OwnershipDiffer` also reads the owner changes
of the default branch for each node that the branch deletes. So a node that the branch deletes gives
a node conflict when the default branch changed its owners or sources, also when the node had no
owner at the start of the branch.

A holder can lose the `HAS_OWNER_SOURCE` mark of a copy from an object template and keep its
owners. The diff shows this holder as an update with the same list at both ends, because the merge
closes the mark on the default branch. Such an update gives no conflict with a change of the list
on the other branch (`ConflictsEnricher._have_same_value`).

The owners and the sources of a relationship, and the owners and the sources that a profile or an
object template gives to its nodes or to one attribute or relationship, show as an attribute with a
reserved name: `<relationship>__owners`, `<relationship>__sources`, `node_metadata__target_owners`,
`<field>__target_owners`, `node_metadata__target_sources` and `<field>__target_sources`. The schema of
the diff branch gives
the field name from the key of the `LineageSet`, so a set whose field the schema lacks is not in the
diff. For a change of the base branch on a kind that the schema of the diff branch does not have, for
example after a kind migration on the base branch, the schema of the base branch gives the name. The merge reads the edges and not the diff, so it still merges that set.
`MergeExclusionPlanBuilder` needs the schema of the source branch to find the set of a resolved
conflict from its reserved name. When that schema lacks the field, the merge skips the resolution
and writes a log line.

The sources of a node show as the attribute `node_metadata__sources`, and the sources of a
relationship as `<relationship>__sources`, each with one `HAS_SOURCE` property that holds the
whole list of sources. The value of each list is a JSON list of the sorted source IDs. The rules of
an owner list apply to each source list: the conflict rule, the two resolutions of the merge, and
the write of the rebase (`is_list_property` and `is_owner_list_path` in
`backend/infrahub/core/ownership/fields.py`).
