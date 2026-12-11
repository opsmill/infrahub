---
paths:
  - "backend/infrahub/core/query/**/*.py"
  - "backend/infrahub/core/manager.py"
  - "backend/infrahub/core/diff/**/*.py"
  - "backend/infrahub/core/migrations/**/*.py"
  - "backend/infrahub/graphql/**/*.py"
---

# Performance benchmarks

Applies when a change adds or alters a Cypher query, or changes how many queries run or how much
data they load or return.

- Add or extend a CodSpeed benchmark in `backend/tests/benchmark/` in the same change. Read the existing benchmarks first and extend one when it already runs the changed path.
- The same applies outside these paths when a change adds a loop of database calls, changes how data is batched or cached, or makes the cost of a request grow with the amount of stored data.
- Give the benchmark an input that reaches the changed path, and assert on the result so a broken input fails the test.
- When the benchmark cannot run in CI, put it in `backend/tests/query_benchmark/` and state why in the pull request description.
- A change that only renames, moves or reformats a query needs no benchmark.

Full reference: `dev/guides/backend/writing-benchmarks.md`.
