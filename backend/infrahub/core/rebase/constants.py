BRANCH_REBASE_LOCK_NAMESPACE = "branch-rebase"
"""The namespace of the lock that the rebase of a branch holds on that branch until it ends."""

REBASE_EDGE_BATCH_SIZE = 10_000
"""How many edges one transaction of a pass of a rebase over the edges of a branch writes.

It is not the setting `database.query_size_limit`, because the time and the memory of the passes were measured with
10,000 edges for each transaction only.
"""
