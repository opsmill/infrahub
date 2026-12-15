"""Print, for each branch, its schema changes with status, operation count and migration counts, and its merge application."""

import sys

from lib import gql

BRANCHES = sys.argv[1:] or [
    "main",
    "sc-many-operations",
    "sc-derived-migrations",
    "sc-failed",
    "sc-long-history",
    "sc-left-out",
    "sc-merged",
    "sc-merge-refused",
    "sc-merge-rolled-back",
    "sc-empty",
]
HISTORY = """query($offset: Int!) { InfrahubSchemaChange(limit: 50, offset: $offset) { count edges { node { name status version source
  operations { count } steps { edges { node { status direction application { type status } migrations { count edges { node { status } } } } } } } } } }"""
MERGE = "query($name: String!) { InfrahubSchemaChangeMergeApplication(source_branch: $name) { status } }"

for branch in BRANCHES:
    edges, offset = [], 0
    while True:
        page = gql(HISTORY, {"offset": offset}, branch=branch)["data"]["InfrahubSchemaChange"]
        edges += page["edges"]
        offset += 50
        if offset >= page["count"]:
            break
    statuses = {}
    for edge in edges:
        statuses[edge["node"]["status"]] = statuses.get(edge["node"]["status"], 0) + 1
    merge = gql(MERGE, {"name": branch})["data"]["InfrahubSchemaChangeMergeApplication"]
    print(f"== {branch}: {len(edges)} schema changes {statuses}; merge application: {merge and merge['status']}")
    for edge in edges[:12]:
        n = edge["node"]
        steps = [
            f"{s['node']['application']['type']}/{s['node']['direction']}/{s['node']['status']} migrations={s['node']['migrations']['count']}"
            for s in n["steps"]["edges"]
        ]
        print(
            f"   {n['name'][:60]:60} {n['status']:8} v{n['version']} {n['source']} ops={n['operations']['count']} steps={steps}"
        )
    if len(edges) > 12:
        print(f"   ... {len(edges) - 12} more")
