"""Prototype for a measurement: keep the core schema that the first test of a worker stores, and attach it for later tests."""

import json
import os
import re
import time

import pytest

ST = {"kept": False, "attached": False, "busy": False, "item": ""}
LOG = []
# These tests read or change every vertex of the graph, so they start from a graph without the kept schema.
WHOLE_GRAPH = re.compile(
    r"core/migrations/|component/patch/|component/telemetry/|component/database/|component/cli/|core/ownership/"
    r"|test_rollback|test_query\.py|test_node_query|test_number_pool_query|test_merge_without_schema_vertices|core/test_node\.py"
    r"|test_core_utils|test_schema_load_edge_timestamps|test_manager_schema|test_migration_counter|test_branch_agnostic_edges"
    r"|test_count_changes|test_repository_history_storage|core/test_branch\.py|test_unfrozen_deleter|core/test_initialization|component/api/"
)


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item):
    ST["item"] = item.nodeid


@pytest.hookimpl(tryfirst=True)
def pytest_sessionstart(session):
    from infrahub.core.schema.manager import SchemaManager as M
    from infrahub.core.timestamp import Timestamp
    from infrahub.database import InfrahubDatabase as D
    from tests.helpers import schema_cache

    orig, store = D.execute_query_with_metadata, M.load_schema_to_db

    async def raw(db, q, **p):
        return (await orig(db, q, p, "kept_schema"))[0]

    async def fingerprint(db):
        v = await raw(db, "MATCH (n:KeptSchema) RETURN elementId(n) AS i, labels(n) AS l, properties(n) AS p")
        e = await raw(
            db,
            "MATCH (:KeptSchema)-[r]->(:KeptSchema) RETURN type(r) AS t, r.branch AS b, r.status AS s, r.from AS f, r.to AS u, count(r) AS c ORDER BY t, b, s, f, u",
        )
        return {
            r["i"]: (tuple(sorted(r["l"])), json.dumps(dict(r["p"]), sort_keys=True, default=str)) for r in v
        }, [tuple(r.values()) for r in e]

    async def keep(manager, db, branch):
        t = time.perf_counter()
        others = await raw(db, "MATCH (n) WHERE NOT n:Root AND NOT n:Branch AND NOT n:NoOwner RETURN count(n) AS c")
        if others[0]["c"]:
            return False
        name = getattr(branch, "name", branch)
        core = schema_cache._get_processed("internal-core").duplicate(name=name)
        core._cache = dict(core._cache)
        ST["hash"] = {
            k: core.get(name=k, duplicate=False).get_hash() for k in core.node_names + core.generic_names_without_templates
        }
        await store(manager, schema=core, db=db, branch=branch, at=Timestamp())
        ST["stored"] = {k: core.get(name=k, duplicate=False) for k in ST["hash"]}
        await raw(db, "MATCH (n) WHERE NOT n:Root AND NOT n:Branch AND NOT n:NoOwner SET n:KeptSchema")
        ST["t0"] = (await raw(db, "MATCH (:KeptSchema)-[e:IS_PART_OF]->(:Root) RETURN DISTINCT e.from AS f"))[0]["f"]
        await raw(db, "CREATE (:KeptRoot:KeptSchema)")
        await raw(
            db,
            "MATCH (k:KeptRoot) MATCH (n:KeptSchema)-[e:IS_PART_OF]->(:Root) CREATE (n)-[x:IS_PART_OF]->(k) SET x = properties(e)",
        )
        ST["print"] = await fingerprint(db)
        await raw(db, "CALL db.prepareForReplanning(60)")
        ST["kept"] = ST["attached"] = True
        LOG.append(f"KEEP {time.perf_counter() - t:.2f}s vertices={len(ST['print'][0])} {ST['item'].split('::')[0]}")
        return True

    async def wipe(db):
        t = time.perf_counter()
        tail = "DETACH DELETE n" if db.is_transaction else "CALL (n) { DETACH DELETE n } IN TRANSACTIONS OF 5000 ROWS"
        if WHOLE_GRAPH.search(ST["item"]):
            await raw(db, "MATCH (n) " + tail)
            ST["kept"] = ST["attached"] = False
            LOG.append(f"DROP {ST['item'].split('::')[0]}")
            return
        await raw(db, "MATCH (n) WHERE NOT n:KeptSchema " + tail)
        if not ST["attached"]:
            return
        await raw(db, "MATCH (:KeptSchema)-[r]->(:KeptSchema) WHERE r.from <> $t DELETE r", t=ST["t0"])
        await raw(db, "MATCH (:KeptSchema)-[r]->(:KeptSchema) WHERE r.to IS NOT NULL REMOVE r.to, r.to_user_id")
        now = await fingerprint(db)
        bad = [i for i, x in ST["print"][0].items() if now[0].get(i) != x]
        if bad:
            rows = [{"i": i, "p": json.loads(ST["print"][0][i][1])} for i in bad]
            await raw(db, "UNWIND $r AS x MATCH (n) WHERE elementId(n) = x.i SET n = x.p", r=rows)
            now = await fingerprint(db)
        ST["attached"] = False
        same = now == ST["print"]
        LOG.append(f"RESET {time.perf_counter() - t:.2f}s restored={len(bad)} identical={same}")
        if not same:
            await raw(db, "MATCH (n) " + tail)
            ST["kept"] = False

    async def execute(self, query, params=None, name="undefined", *a, **k):
        if ST["busy"]:
            return await orig(self, query, params, name, *a, **k)
        if name == "refresh_planner_statistics" and ST["kept"]:
            return [], {}
        if name == "delete_all_nodes" and ST["kept"]:
            await wipe(self)
            return [], {}
        return await orig(self, query, params, name, *a, **k)

    async def load(self, schema, db, branch=None, limit=None, **k):
        t = time.perf_counter()
        kinds = schema.node_names + schema.generic_names_without_templates
        core = schema_cache._PROCESSED.get("internal-core")
        full = limit is None and not ST["busy"] and core is not None and set(core.node_names) <= set(kinds)
        extra = []
        if full:
            # Storing the core schema also gives ids to the kinds of the registry, so the comparison comes first.
            known = ST.get("hash") or {
                x: core.get(name=x, duplicate=False).get_hash()
                for x in core.node_names + core.generic_names_without_templates
            }
            extra = [x for x in kinds if x not in known or schema.get(name=x, duplicate=False).get_hash() != known[x]]
        if full and not ST["kept"] and not WHOLE_GRAPH.search(ST["item"]):
            ST["busy"] = True
            try:
                full = await keep(self, db, branch)
            finally:
                ST["busy"] = False
        elif full and ST["kept"] and not ST["attached"]:
            await raw(
                db,
                "MATCH (root:Root) MATCH (n:KeptSchema)-[e:IS_PART_OF]->(:KeptRoot) CREATE (n)-[x:IS_PART_OF]->(root) SET x = properties(e)",
            )
            ST["attached"] = True
        else:
            full = False
        if not full:
            r = await store(self, schema=schema, db=db, branch=branch, limit=limit, **k)
            if limit is None:
                LOG.append(f"STORE {time.perf_counter() - t:.2f}s kinds={len(kinds)} {ST['item'].split('::')[0]}")
            return r
        for x in ST["hash"]:
            if x not in extra:
                schema.set(name=x, schema=ST["stored"][x].duplicate())
        if extra:
            await store(self, schema=schema, db=db, branch=branch, limit=extra, **k)
        LOG.append(f"USE {time.perf_counter() - t:.2f}s extra={len(extra)}")

    D.execute_query_with_metadata = execute
    M.load_schema_to_db = load


def pytest_sessionfinish(session):
    with open(f"kept-schema-{os.environ.get('PYTEST_XDIST_WORKER', 'main')}.txt", "w") as f:
        f.write("\n".join(LOG) + "\n")
