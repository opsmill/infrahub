---
name: neo4j-cypher-guide
description: Comprehensive guide for writing modern Neo4j Cypher queries. Essential for text2cypher MCP tools and LLMs generating Cypher queries. Covers removed/deprecated syntax, modern replacements, CALL subqueries for reads, COLLECT patterns, sorting best practices, set-based writes, Quantified Path Patterns (QPP) for efficient graph traversal, and how to choose the entry point of a query so the plan starts with an index seek instead of a label scan.
---

# Neo4j Modern Cypher Query Guide

This skill helps generate Neo4j Cypher queries using modern syntax patterns and avoiding deprecated features. It focuses on efficient query patterns for graph traversal, data retrieval, and set-based writes.

## Quick Compatibility Check

These forms fail with an error:

- ❌ Pattern expression used as a value, `size((n)-->())` → Use `COUNT {}`, `COLLECT {}` or a pattern
  comprehension
- ❌ Aggregate combined with a value that is not projected, `RETURN n.a, n.b + count(*)` → Project the
  value with `WITH` first. `RETURN n.a, count(*)` is valid
- ❌ List used as a boolean → Use `size(list) > 0`

These forms run, but avoid them:

- ❌ `id()`, which is deprecated → Use `elementId()`
- ❌ The same relationship variable twice in one `MATCH`, which returns no rows → Use unique variable
  names

## Core Principles for Query Generation

1. **Use modern syntax patterns** - QPP for complex traversals, CALL subqueries for complex reads
2. **Optimize during traversal** - Filter early within patterns, not after expansion
3. **Choose where nulls go when sorting** - A null filter drops rows, see [Sorting rule](#sorting-rule)
4. **Explicit is better than implicit** - Always use explicit grouping and type checking
5. **Write set-based, not per-node** - One query with a `WHERE`/property condition beats fetching
   nodes and mutating them one by one (an N+1). E.g. delete all rows for one owner in one shot:

   ```cypher
   MATCH (n:Preference { owner_id: $owner_id })
   DETACH DELETE n
   ```

   not "fetch matching nodes, then run one DELETE per node".

## Sorting rule

Neo4j sorts `null` as the largest value: last in ascending order, first in descending order. Filter
nulls only when a row without the value does not belong in the result. A filter added to tidy the
order removes nodes from the list the user reads.

```cypher
// Every node belongs in the list: nulls last in descending order
MATCH (n:Node)
RETURN n.name, n.value
ORDER BY n.value IS NULL, n.value DESC

// Only nodes with a value belong in the list
MATCH (n:Node)
WHERE n.value IS NOT NULL
RETURN n.name, n.value
ORDER BY n.value DESC
```

Cypher has no `NULLS LAST` or `NULLS FIRST`: both are syntax errors.

An unset Infrahub attribute is not a Cypher null. Its `AttributeValue` holds the text of the
`NULL_VALUE` constant, so `IS NULL` does not match it. Pass the constant as a parameter:

```cypher
// Unset attributes last
MATCH (a:Attribute {name: $name})-[:HAS_VALUE]->(av:AttributeValue)
RETURN a.uuid, av.value
ORDER BY av.value = $null_value, av.value DESC
```

## Query Pattern Selection Guide

### For Simple Queries

Use standard Cypher patterns with modern syntax:

```cypher
MATCH (n:Label {property: $value})
WHERE n.otherProperty IS :: STRING
RETURN n
```

### For Variable-Length Paths

Use Quantified Path Patterns (QPP) when a hop has its own conditions or more than one relationship.
Keep the arrow: `-[]-{1,5}` follows relationships in both directions. A quantified relationship gets
the same plan as the older form.

```cypher
// Same result as: MATCH (a)-[*1..5]->(b)
MATCH (a)-[]->{1,5}(b)

// With filtering:
MATCH (a)((n WHERE n.active)-[]->(m)){1,5}(b)
```

### For Aggregations

Use COUNT{}, EXISTS{}, and COLLECT{} subqueries:

```cypher
MATCH (p:Person)
WHERE count{(p)-[:KNOWS]->()} > 5
RETURN p.name,
       exists{(p)-[:MANAGES]->()} AS isManager
```

### For Complex Read Operations

Use CALL subqueries for sophisticated data retrieval:

```cypher
MATCH (d:Department)
CALL (d) {
  MATCH (d)<-[:WORKS_IN]-(p:Person)
  WHERE p.salary IS NOT NULL  // Filter nulls
  WITH p ORDER BY p.salary DESC
  LIMIT 3
  RETURN collect(p.name) AS topEarners
}
RETURN d.name, topEarners
```

## Common Query Transformations

### Counting Patterns

```cypher
// Old: RETURN size((n)-[]->())
// Modern: RETURN count{(n)-[]->()}
```

### Checking Existence

```cypher
// Old: WHERE exists((n)-[:REL]->())
// Modern: WHERE EXISTS {MATCH (n)-[:REL]->()}
// Also valid: WHERE exists{(n)-[:REL]->()}
```

### Element IDs

```cypher
// Old: WHERE id(n) = 123
// Modern: WHERE elementId(n) = "4:abc123:456"
// Note: elementId returns a string, not integer
```

## When to Load Reference Documentation

Load the appropriate reference file when:

### references/deprecated-syntax.md

- Migrating queries from older Neo4j versions
- Encountering syntax errors with legacy queries
- Need complete list of removed/deprecated features

### references/subqueries.md

- Working with CALL subqueries for reads
- Using COLLECT or COUNT subqueries
- Handling complex aggregations
- Implementing sorting with null filtering

### references/qpp.md

- Optimizing variable-length path queries
- Need early filtering during traversal
- Working with paths longer than 3-4 hops
- Complex pattern matching requirements

### references/entry-points.md

- A plan starts with `NodeByLabelScan` or `UnionNodeByLabelsScan` where you expected an index seek
- Writing a query that starts from a relationship's `branch` index
- The indexed edge is not the first hop of the pattern

To find out why an existing query is slow, or which queries fail on a large instance, use the
`optimizing-neo4j-cypher-query` skill.

## Query Generation Checklist

Before finalizing any generated query:

1. ✅ No deprecated functions (id, btree indexes, etc.)
2. ✅ Explicit grouping for aggregations
3. ✅ Nulls dropped or placed on purpose in every `ORDER BY`
4. ✅ Appropriate subquery patterns for reads
5. ✅ Same direction and bounds after rewriting a variable-length path
6. ✅ Use COUNT{} instead of size() for pattern counting
7. ✅ Variable scope clauses in CALL subqueries
8. ✅ Unique variable names for relationships

## When This Guide Does Not Answer

Open the page of the Cypher manual instead of guessing:

| You need | Page |
|---|---|
| The syntax of a clause | [Clauses](https://neo4j.com/docs/cypher-manual/25/clauses/) |
| The name, the arguments or the result of a function | [Functions](https://neo4j.com/docs/cypher-manual/25/functions/) |
| The version that added, deprecated or removed a form | [Additions, deprecations and removals](https://neo4j.com/docs/cypher-manual/25/deprecations-additions-removals-compatibility/) |
| The result of a comparison or a list check with `null` | [Working with null](https://neo4j.com/docs/cypher-manual/25/values-and-types/working-with-null/) |
| The shortest path between two nodes | [Shortest paths](https://neo4j.com/docs/cypher-manual/25/patterns/shortest-paths/) |
| A write that commits in batches | [CALL subqueries in transactions](https://neo4j.com/docs/cypher-manual/25/subqueries/subqueries-in-transactions/) |

The manual describes the newest Neo4j release. Check the labels of a form before you use it:

- **"Introduced in"**: the version must not be later than the Neo4j image in `docker-compose.yml`.
- **"Cypher 25 only"**: do not use the form. Infrahub sends queries without a Cypher version, so an
  instance with an older Neo4j configuration runs them as Cypher 5. Run `EXPLAIN` with the prefix
  `CYPHER 5` and again with `CYPHER 25`: both must succeed.

Where the manual and this guide differ, follow this guide. The manual does not cover how Infrahub
stores branches and unset attributes.

## Error Resolution Patterns

### "Implicit grouping key" errors

```cypher
// Problem: RETURN n.prop, count(*) + n.other
// Solution: WITH n.prop AS prop, n.other AS other, count(*) AS cnt
//          RETURN prop, cnt + other
```

### No rows from a repeated relationship variable

```cypher
// Problem: MATCH (a)-[r*]->(), (b)-[r*]->()
// Solution: MATCH (a)-[r1*]->(), (b)-[r2*]->()
```

## Performance Tips

1. **Start with indexed properties** - Always anchor patterns with indexed lookups
2. **Write path conditions per hop** - A condition on `nodes(path)` can make Neo4j expand every path
   first, see `references/qpp.md`
3. **Limit expansion depth** - Use reasonable upper bounds in quantifiers
4. **Use EXISTS for existence checks** - More efficient than counting
5. **Profile queries** - Use PROFILE to identify bottlenecks
6. **Leave indexed properties unwrapped** - `toString(n.uuid) IN $ids` cannot use the `uuid` index

## Entry Point of a Branch-Scoped Query

Build one query text per entry point, and check the first operator of each plan with `EXPLAIN`.
Neo4j plans a query text once per parameter type, such as `null` or a list, and per length range of
a list or string, then reuses the plan for every value of that type and range. A
`$ids IS NULL OR n.uuid IN $ids` check plans a `NodeByLabelScan` instead of the `Node(uuid)` seek
whether `$ids` is `null` or a list, and a `{branch: $branch_name}` seek gets the same plan on a
small branch and on the default branch.

- **The node uuids are known**: keep the `:Node` label and pass one list, `WHERE n.uuid IN $ids`,
  so the plan starts with a `NodeIndexSeek` on `Node(uuid)`. Use this entry whenever the query can
  run on the default branch, where a `branch` index seek reads nearly every edge of the type.
- **Only the branch is known**: match the indexed edge without node labels. A small label, such as
  a kind label, or `:Root` or `:Node` on an instance with few branches, can make the plan start
  with a `NodeByLabelScan`. Check the labels after a `CALL () { ... }` subquery, or after `WITH DISTINCT`
  on the start node when a second `MATCH` expands from it. A label check in the same `MATCH`, or
  after a plain `WITH`, brings the scan back.
- The `branch` index exists only for the edge types listed in `backend/infrahub/core/graph/index.py`.
  A type union such as `HAS_ATTRIBUTE|IS_RELATED {branch: $branch_name}` plans one seek per type.

```cypher
// ❌ A kind label with few vertices makes the plan start with NodeByLabelScan
MATCH (n:InfraDevice)-[r:HAS_ATTRIBUTE {branch: $branch_name}]->(a:Attribute)

// ✅ The seek runs first, and the labels filter its rows
CALL () {
    MATCH (n)-[r:HAS_ATTRIBUTE {branch: $branch_name}]->(a)
    RETURN n, r, a
}
WITH n, r, a
WHERE n:InfraDevice AND a:Attribute
```

Load `references/entry-points.md` for why the planner prefers the label scan, which plan operators
to look for, and patterns where the indexed edge is not the first hop.

## Modern Cypher Features

### Label Expressions

```cypher
WHERE n:Label1|Label2  // OR
WHERE n:Label1&Label2  // AND
WHERE n:!Archived      // NOT
```

### Dynamic Labels and Types

Labels and relationship types accept parameters (Neo4j 5.26+):

```cypher
MATCH (n:$($label))                    // dynamic node label
MATCH (a)-[r:$($rel_type)]->(b)        // dynamic relationship type
```

Choosing between a dynamic label and interpolating the label into the query text is a performance
tradeoff, not a style rule: each interpolated variant is planned and cached separately, but the
planner generally does better with a static label than a dynamic one. If the label is the primary
filter of the `MATCH`, prefer a static/interpolated label; when other indexed predicates carry the
filtering, a dynamic label is more likely to be acceptable. When in doubt, `PROFILE` both.

### Type Predicates

```cypher
WHERE n.prop IS :: STRING
WHERE n.value IS :: INTEGER NOT NULL
WHERE n.data IS :: LIST<STRING>
```

### Subquery Patterns for Reads

- COUNT{} - Count patterns efficiently
- EXISTS{} - Check pattern existence
- COLLECT{} - Collect complex results
- CALL{} - Execute subqueries for complex reads

### Quantified Path Patterns

- Inline filtering during traversal
- Access to nodes and relationships in patterns
- Support for complex, multi-hop patterns
