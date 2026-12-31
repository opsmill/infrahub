---
paths:
  - "backend/infrahub/**/*.py"
---

# Performance benchmarks

Applies when a change adds or alters a Cypher query, or changes how many queries run or how much
data they load or return.

- Make sure a CodSpeed benchmark in `backend/tests/benchmark/` covers the changed path. Read the existing benchmarks first: keep one that already runs the changed path, extend one that runs a neighbouring path, and add a new one in the same change when none does.
- The same applies when a change adds a loop of database calls, changes how data is batched or cached, or makes the cost of a request grow with the amount of stored data.
- Give the benchmark an input that reaches the changed path, and assert on the result so a broken input fails the test.
- When the change alters a filter or a search, keep an existing benchmark only if its value matches most of the nodes. With a value that few nodes hold, the changed step handles few rows and the benchmark reports "no change".
- When the change adds or alters a grouping, a `DISTINCT`, a sort or a collected list, check the memory of Neo4j with `check_peak_memory`, and run the benchmark once on the parallel runtime locally. CI runs on the default runtime, which can use far less memory for the same query.
- When the benchmark cannot run in CI, put it in `backend/tests/query_benchmark/` and state why in the pull request description.
- The result CI compares counts the CPU work of the Python process, not the time Neo4j spends on a query: when a change is about the speed of a query, put a before and after time of a changed query in the pull request description.
- A change that only renames, moves or reformats a query needs no benchmark.

Full reference: `dev/guides/backend/writing-benchmarks.md`.
