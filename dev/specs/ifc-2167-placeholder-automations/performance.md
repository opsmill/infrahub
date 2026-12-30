# TemplateFingerprint index benchmark
Local performance evidence for Decision 3 (IFC-2167).

## Decision supported by the measurements

The benchmark recommends one non-unique RANGE index on `TemplateFingerprint(branch)` for the tested workload, subject to maintainer approval in PR A. The branch lookup helps both deletion and the per-key lookup inside the batched upsert. At 1,000 branches it cuts the median time for 20 existing-key merges from 230.11 ms to 1.47 ms before commit. The extra maintenance cost on new entries is measured separately below. This benchmark does not exercise the family lock or test uniqueness.

## Database and workload

Neo4j Community 2026.10.1 in a dedicated local Docker container, capped at two CPUs and 2 GiB of RAM (768 MiB maximum heap, 384 MiB page cache). One local Bolt client using the Neo4j Python driver 6.4.1. Each synthetic branch owns 20 display-label and 20 HFID fingerprints. Both experiments include one million additional nodes of an unrelated label and a common index on `Branch(name)`. There is no uniqueness constraint. The synthetic graph models record counts and selectivity; it does not reproduce an Infrahub deployment's relationships, concurrent writes, storage latency or lock contention.

## Query cost by index and scale

Each cell pair reports median client milliseconds and total logical database hits from a separate PROFILE execution. One warm-up and seven timed transactions per scenario, with results fully consumed. Writes were rolled back after timing. At 25 branches there are 1,000 fingerprints and the read returns 500 rows. At 1,000 branches there are 40,000 fingerprints and the read returns 20,000 rows. Deleting a branch removes 40 records; the upsert matches 20 existing records. Logical hits are not physical disk reads.

| Branches | Fingerprint index | Read family (ms / hits) | Delete branch (ms / hits) | Upsert 20 (ms / hits) |
|---:|---|---:|---:|---:|
| 25 | none | 6.15 / 3,501 | 2.63 / 2,041 | 22.01 / 50,480 |
| 25 | branch | 5.64 / 3,501 | 1.53 / 81 | 2.44 / 2,080 |
| 25 | family | 4.63 / 2,001 | 1.46 / 2,041 | 5.28 / 20,480 |
| 25 | composite | 4.68 / 3,501 | 1.30 / 2,041 | 2.30 / 100 |
| 1,000 | none | 122.97 / 140,001 | 7.86 / 80,041 | 230.11 / 2,000,480 |
| 1,000 | branch | 122.05 / 140,001 | 0.87 / 81 | 1.47 / 2,080 |
| 1,000 | family | 127.44 / 80,001 | 8.28 / 80,041 | 86.96 / 800,480 |
| 1,000 | composite | 124.18 / 140,001 | 7.98 / 80,041 | 1.18 / 100 |

The composite index uses (family, branch, kind). With the branch index, the large-dataset upsert uses 2,080 logical hits instead of 2,000,480, and deletion uses 81 instead of 80,041. The family-only index cuts family-read hits but does not reduce its median latency at this scale. The label scan does not visit the million unrelated nodes.

## Write overhead through commit

A separate run used the 1,000-branch dataset. Direct CREATE isolates the cost of adding index entries because neither variant needs to look up a fingerprint. SET locates existing nodes by element ID and changes only the unindexed fingerprint value. The two MERGE workloads measure the combined lookup, write and commit cost of the contract query. The existing-key MERGE assigns the value already written by the preceding SET; the new-key MERGE inserts 20 records. Temporary records were deleted after each committed insert, outside the timer.

Eight blocks used index states off/on/on/off/on/off/off/on. Each block ran two warm-ups and five measured repetitions per operation, giving 20 samples per operation and index state. Total time runs from before opening the transaction through commit acknowledgement. Commit time measures just the client commit call. Index creation, warm-ups and cleanup are excluded. The p95 is the nearest-rank 95th percentile.

| Operation per transaction | Total median, off → on (ms) | Median difference | Total p95, off → on (ms) | Commit median, off → on (ms) |
|---|---:|---:|---:|---:|
| create20 | 4.03 → 3.26 | -0.77 ms (-19.1%) | 5.95 → 5.01 | 1.62 → 1.41 |
| create1000 | 11.04 → 11.59 | +0.54 ms (+4.9%) | 17.27 → 13.74 | 4.15 → 4.48 |
| set20 | 4.06 → 3.83 | -0.22 ms (-5.5%) | 6.45 → 5.34 | 1.77 → 1.59 |
| merge_existing20 | 233.48 → 4.24 | -229.24 ms (-98.2%) | 246.52 → 6.85 | 3.93 → 1.49 |
| merge_new20 | 247.28 → 4.17 | -243.11 ms (-98.3%) | 255.64 → 5.80 | 4.39 → 1.55 |

For a 1,000-row direct insert, the median increased by 0.54 ms (+4.9%, computed before rounding); the indexed p95 was lower. The 20-row direct insert had no observed median penalty. The direction differs across workloads and small differences should not be generalized. For the actual new-key upsert, the indexed median was 4.17 ms versus 247.28 ms without the index, including commit.

The direct CREATE rows quantify the observed maintenance overhead at each batch size. The MERGE rows include the benefit of finding the target as well as that maintenance cost. Interpret small differences against the sample spread. Commit timing alone does not capture work the database performs while executing the write. These are warm-cache, single-client latencies; disk footprint, background checkpoint I/O and throughput under concurrency were not measured.

## Reproduction and raw measurements

Use two separate empty, disposable Neo4j databases with the configuration above, and pass each database's local Bolt port to its script. The scripts reject populated databases. The first script leaves its generated baseline in place; the second commits real changes.

- [Query benchmark script](benchmark-data/benchmark.py) and [all 168 individual timings, query plans' operator names and logical hits](benchmark-data/results.jsonl).
- [Committed-write benchmark script](benchmark-data/commit_benchmark.py) and [all 200 measured transactions with total and commit times](benchmark-data/committed-writes.jsonl).
