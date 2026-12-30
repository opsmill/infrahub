"""Run against an EMPTY disposable local Neo4j database: python benchmark.py PORT > results.jsonl"""
import sys, time, json, statistics
from neo4j import GraphDatabase

port = int(sys.argv[1])
driver = GraphDatabase.driver(f"bolt://127.0.0.1:{port}", auth=None)
s = driver.session(database="neo4j")

def run(q, **params):
    return s.run(q, params).consume()

if s.run("MATCH (n) RETURN count(n) AS n").single()["n"]:
    raise SystemExit("Requires an empty disposable database")

def hits(plan):
    return plan.get("dbHits", 0) + sum(map(hits, plan.get("children", [])))

def ops(plan):
    return [plan["operatorType"].split("@")[0]] + [x for c in plan.get("children", []) for x in ops(c)]

def bench(label, query, params, expected):
    def execute(profile):
        with s.begin_transaction() as tx:
            start = time.perf_counter()
            result = tx.run(("PROFILE " if profile else "") + query, params)
            rows = sum(1 for _ in result)
            summary = result.consume()
            elapsed = (time.perf_counter()-start)*1000
            actual = (rows,summary.counters.nodes_deleted,summary.counters.properties_set)
            assert actual == expected, actual
            tx.rollback()
            return elapsed, summary.profile
    execute(False)
    times = [round(execute(False)[0],2) for _ in range(7)]
    _, plan = execute(True)
    print(json.dumps(dict(branches=branches,fingerprints=branches*40,index=mode,query=label,
                          median_ms=statistics.median(times),times_ms=times,db_hits=hits(plan),
                          operators=ops(plan))),flush=True)

for _ in range(100):
    run("UNWIND range(1,10000) AS i CREATE (:BenchNode {value:i})")
run("CREATE INDEX bench_branch_name FOR (b:Branch) ON (b.name)")
read = "MATCH (f:TemplateFingerprint {family:$family}) RETURN f.branch,f.kind,f.fingerprint"
delete = "MATCH (f:TemplateFingerprint {branch:$branch_name}) DETACH DELETE f"
upsert = """UNWIND $records AS r MATCH (:Branch {name:r.branch})
MERGE (f:TemplateFingerprint {family:r.family,branch:r.branch,kind:r.kind})
ON CREATE SET f.uuid=r.uuid SET f.fingerprint=r.fingerprint"""
for first, branches in [(0,25),(25,1000)]:
    for lo in range(first,branches,25):
        run("""UNWIND range($lo,$hi) AS i CREATE (b:Branch {name:toString(i)})
        WITH b UNWIND ['display_label','hfid'] AS family UNWIND range(1,20) AS k
        CREATE (:TemplateFingerprint {branch:b.name, family:family, kind:toString(k),
        fingerprint:$hash, uuid:randomUUID()})""",lo=lo,hi=min(lo+24,branches-1),hash="a"*64)
    for mode, keys in [('none',None),('branch','f.branch'),('family','f.family'),
                       ('composite','f.family,f.branch,f.kind')]:
        if keys:
            run(f"CREATE RANGE INDEX bench_fp FOR (f:TemplateFingerprint) ON ({keys})")
        run("CALL db.awaitIndexes()")
        branch = str(branches//2)
        bench("read_family",read,dict(family="display_label"),(branches*20,0,0))
        bench("delete_branch",delete,dict(branch_name=branch),(0,40,0))
        records = [dict(branch=branch,kind=str(k),family='display_label',uuid='unused',fingerprint='b'*64)
                   for k in range(1,21)]
        bench("update_20",upsert,dict(records=records),(0,0,20))
        if keys:
            run("DROP INDEX bench_fp")
s.close()
driver.close()
