from infrahub.lock import GLOBAL_GRAPH_LOCK, GLOBAL_SCHEMA_LOCK

BRANCH_REBASE_LOCK_NAMESPACE = "branch-rebase"
"""The namespace of the lock that the rebase of a branch holds on that branch until it ends."""

GLOBAL_LOCKS_OF_A_REBASE = (GLOBAL_GRAPH_LOCK, GLOBAL_SCHEMA_LOCK)
"""The names of the locks that a rebase shares with every other change of the whole graph, and that a stopped rebase can leave."""

REBASE_EDGE_BATCH_SIZE = 10_000
"""How many edges one transaction of a pass of a rebase over the edges of a branch writes.

It is not the setting `database.query_size_limit`, because the time and the memory of the passes were measured with
10,000 edges for each transaction only.
"""

RETIREMENT_BATCH_SIZE = 500
"""How many deleted-node uuids one retirement query of a rebase evaluates at a time."""

UPGRADE_REBASE_GRACE_PERIOD_SECONDS = 0
"""How long a rebase that an upgrade runs reads an earlier rebase of the branch as running after it started.

A rebase holds the rebase lock of its branch for as long as the branch holds its start time, so the holder of that lock
alone tells whether the rebase runs, and a rebase that stopped with the instance is ended whatever its start time.
"""
