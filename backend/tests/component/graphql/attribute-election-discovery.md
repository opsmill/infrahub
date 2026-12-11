# Keep attribute elections on HEAD reads

**No-go.** Keep all four elections. Even a normal branch override returns an extra inherited value
without the `HAS_VALUE` election. A request snapshot limits which edges are visible; it does not
choose among edges visible at that snapshot. Keep optional elections not tested here as well.

## Ordinary writes

- A branch override returned `180` once. Without the `HAS_VALUE` election it returned both `170`
  and `180` once.
- An agnostic field stored on the global branch returned `170` once at the implicit snapshot
  captured before writing `180`. An explicit branch-agnostic read at the same time also returned
  `170` once; an explicit read after the write returned `180` once. Each single-election removal
  matched those three reads. This is a single-visible-edge control, not an eligibility rule.

## Adversarial raw edges

These fixtures insert graph shapes directly; they do not assert that normal writes produce them.

A kind migration control uses two vertices with the same UUID. A historical read returns only the
previous vertex's value, and a read after the migration boundary returns only the replacement
vertex's value. This checks the canonical query against a synthetic migration shape.

| Removed election | Canonical rows | Candidate rows |
| --- | --- | --- |
| `HAS_ATTRIBUTE` or `HAS_VALUE`, with a winning branch tombstone | No row on the user branch or in the branch-agnostic read. Main and the historical user-branch read each returned one inherited row. | One inherited row in every read, including the two where the canonical row was absent. |
| `HAS_VALUE`, with distinct values tied on branch level and start time | One of the two rows. The query has no tie breaker. | Both rows once, with their respective values and default flags. |
| Profile `HAS_SOURCE`, with active and deleted edges tied on branch level and start time | One row with `is_from_profile=true`. Active wins the status tie breaker. | Two rows, one with `is_from_profile=true` and one with `false`. |
| `HAS_VALUE` or `IS_PROTECTED`, with identical duplicate edges | One row before and after migration 020's deduplication queries. | Two identical rows before repair, one matching row after repair. |
| `HAS_VALUE`, with an incorrectly elevated global edge and a newer main edge | The global value before migration 052's repair query; the newer main value after repair. | Both rows once before and after repair. |

Migration 020 establishes a match for the repaired duplicate fixture only. Migration 052 fixes
rank, not the number of visible edges. Neither repair makes an election eligible for removal.

Run the comparison against a disposable Neo4j database:

```bash
uv run pytest backend/tests/component/graphql/test_attribute_election_discovery.py -q
```

Each candidate removes one selector's `ORDER BY` and `LIMIT 1` from the rendered
`NodeListGetAttributeQuery`. It uses the same parameters, traversals, and projection as the
canonical query. The assertions count raw rows by node UUID, attribute name, scalar value, default
flag, protection flag, and profile flag before the application can group rows.
