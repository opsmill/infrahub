"""python commit_benchmark.py PORT > committed-writes.jsonl (empty disposable Neo4j only)."""
import json
import sys
import time
from neo4j import GraphDatabase

driver = GraphDatabase.driver(f"bolt://127.0.0.1:{int(sys.argv[1])}", auth=None)
s = driver.session(database="neo4j")
def run(query, **params):
    return s.run(query, params).consume()

if s.run("MATCH (n) RETURN count(n) AS n").single()["n"]:
    raise SystemExit("Expected an empty database.")
for _ in range(100):
    run("UNWIND range(1,10000) AS i CREATE (:BenchNode {value:i})")
run("CREATE INDEX bench_branch_name FOR (b:Branch) ON (b.name)")
for lo in range(0,1000,25):
    run("""UNWIND range($lo,$lo+24) AS i CREATE (b:Branch {name:toString(i)})
    WITH b UNWIND ['display_label','hfid'] AS family UNWIND range(1,20) AS k
    CREATE (:TemplateFingerprint {branch:b.name, family:family, kind:toString(k),
    fingerprint:$hash, uuid:randomUUID()})""",lo=lo,hash="a"*64)
ids = s.run("""MATCH (f:TemplateFingerprint {branch:'500',family:'display_label'})
               RETURN collect(elementId(f)) AS ids""").single()["ids"]
assert len(ids)==20
create = "UNWIND $records AS r CREATE (f:TemplateFingerprint) SET f=r"
update = "UNWIND $ids AS id MATCH (f) WHERE elementId(f)=id SET f.fingerprint=$hash"
merge = """UNWIND $records AS r MATCH (:Branch {name:r.branch})
MERGE (f:TemplateFingerprint {family:r.family,branch:r.branch,kind:r.kind})
ON CREATE SET f.uuid=r.uuid SET f.fingerprint=r.fingerprint"""
cases = [('create20',create,20),('create1000',create,1000),('set20',update,20),
         ('merge_existing20',merge,20),('merge_new20',merge,20)]
for block, indexed in enumerate([False,True,True,False,True,False,False,True]):
    run("DROP INDEX bench_fp IF EXISTS")
    if indexed:
        run("CREATE RANGE INDEX bench_fp FOR (f:TemplateFingerprint) ON (f.branch)")
    run("CALL db.awaitIndexes()")
    for rep in range(7):
        for case,q,n in cases:
            h = format(block*100+rep+1,'064x')
            params = {'ids':ids,'hash':h} if case=='set20' else {'records':[
                dict(branch='500',kind=str(k+1) if case=='merge_existing20' else 'temp'+str(k),
                     family='display_label',uuid='bench-'+str(k),fingerprint=h) for k in range(n)]}
            start=time.perf_counter_ns()
            with s.begin_transaction() as tx:
                counters=tx.run(q,params).consume().counters
                before=time.perf_counter_ns()
                tx.commit()
                end=time.perf_counter_ns()
            inserted=case.startswith('create') or case=='merge_new20'
            assert counters.nodes_created==(n if inserted else 0)
            assert counters.properties_set >= n
            if inserted:
                deleted=run("""MATCH (f:TemplateFingerprint {branch:'500'}) WHERE f.kind STARTS WITH 'temp'
                               DELETE f""").counters.nodes_deleted
                assert deleted==n
            if rep>=2:
                print(json.dumps(dict(block=block,rep=rep,index=indexed,query=case,
                    total_ms=(end-start)/1e6,commit_ms=(end-before)/1e6)),flush=True)
s.close()
driver.close()
