# Reading a plan and recognizing the problem

## What to read, in this order

1. **The bottom row**: the entry point. `NodeIndexSeek`, `NodeUniqueIndexSeek` and
   `DirectedRelationshipIndexSeek` start from an index. `NodeByLabelScan` and `AllNodesScan` read
   everything.
2. **`DB Hits` against the rows returned**: millions of hits for a few rows means the query reads data
   it does not need.
3. **`Rows` from the bottom up**: the operator where the number of rows jumps is where the work starts.
4. **`Memory`**: `Distinct`, `EagerAggregation`, `Sort` and `Eager` hold their rows. `Top` holds only the
   rows of the page.
5. **`Estimated Rows` against `Rows`**: a difference of 10 times or more means that the planner chose
   the plan from a wrong estimate.

## The query runs out of memory

### A list is part of a `DISTINCT` row

```cypher
// ❌ Neo4j counts the list once for each distinct row
MATCH (n)-[:HAS_ATTRIBUTE]->(attr)
WITH DISTINCT n, attr, branch_windows

// ✅ Make the rows distinct in a subquery that does not import the list. The list stays available after it
CALL (n) {
    MATCH (n)-[:HAS_ATTRIBUTE]->(attr)
    RETURN DISTINCT attr
}
```

The memory grows with the rows multiplied by the length of the list, so a list with one item per open
branch makes the query fail on an instance with many branches. A `UNION` and a grouping hold the list in
the same way, see `dev/knowledge/backend/query-pattern.md`.

- Look for the `Distinct` operator. `OrderedDistinct` does not hold the rows, and the planner can use
  either one for the same query text, depending on the order of the rows
- Read the `Details` of `Distinct`. The planner can add one for a `MATCH`, and it can still name a list
  that an earlier plain `WITH` left out. `WITH DISTINCT n` before that `MATCH` keeps the list out

### Every row is held before the first one is returned

`Sort`, `EagerAggregation` and `Eager` read all their input first.

- Use `ORDER BY` with `LIMIT` in the same clause, so the plan has `Top` instead of `Sort`
- Collect ids, not nodes with their properties
- Never move `LIMIT` before the sort to save memory: it returns other rows
- For a write, process the nodes in batches, each in its own transaction

## The query reads the whole kind for a small answer

### The entry point has no label

```cypher
// ❌ No index applies: the plan starts at every node of the other label in the pattern
MATCH (interface:TestingInterface)-[:IS_RELATED]-(rel)-[:IS_RELATED]-(peer)
WHERE peer.uuid IN $ids

// ✅ The index on Node(uuid) is the entry point
MATCH (interface:TestingInterface)-[:IS_RELATED]-(rel)-[:IS_RELATED]-(peer:Node)
WHERE peer.uuid IN $ids
```

### The query starts at a node with very many relationships

An IP namespace, a pool or a group can be related to every node of a kind. Start from the most
selective condition, such as the attribute value, and check the relationship to the large node last.

When the user opens the large node itself, the query has to read its relationships. Then remove the work
that the answer does not need, such as the sort of a query that only counts.

### A function hides the index

`toString(n.uuid) = $id` scans the label. `n.uuid = $id` uses the index. Convert the parameter in Python.

### One query text serves two cases

```cypher
// ❌ Neo4j plans both parts, and the scan runs also when $ids is a list
MATCH (n:Node) WHERE $ids IS NOT NULL AND n.uuid IN $ids RETURN n
UNION
MATCH (n:Node) WHERE $ids IS NULL RETURN n

// ❌ The same scan in one clause
MATCH (n:Node) WHERE $ids IS NULL OR n.uuid IN $ids RETURN n
```

Build one query text per case in Python.

### `NodeByLabelScan` followed by `Filter`

A property is checked on every node of the label. Rewrite the condition to start from a value that has
an index. When the same operator is slow in several queries and no index fits, propose one.

### `Expand(All)` followed by `Filter` on `branch`, `from` or `status`

The query reads every relationship of a node to keep a few. Start from the `branch` index of the
relationship when only the branch is known. `neo4j-cypher-guide` describes which entry point fits.

## The work grows faster than the data

### An expansion is repeated for every row

A subquery or a second path inside a row that already lists many nodes multiplies the two numbers.
Collect the distinct nodes first, then check each one once.

### A path condition is checked after the expansion

A condition that needs the complete path makes Neo4j expand every path first. Write the condition
inside the hop. `neo4j-cypher-guide` shows both forms.

### `CartesianProduct` of two large inputs

Two patterns have no relationship between them. Add the relationship when the result requires it. A
`WITH` between the two `MATCH` clauses does not change the plan. The operator is harmless when each side
returns one row.

## The planner chooses the wrong entry point

Check the estimate of both candidates in the plan. Build a query text without the label that attracts
the scan, or add a hint such as `USING INDEX n:Node(uuid)`. Use a hint only when `PROFILE` shows that
the other plan is better, because the hint stays when the data changes.
