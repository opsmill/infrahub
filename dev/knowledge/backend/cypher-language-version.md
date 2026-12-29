# Cypher Language Version

> Part of: `dev/knowledge/backend/` | Related: [Query Pattern](query-pattern.md), [Cypher Runtimes and Row Order](cypher-runtimes.md)

Write every query so that Cypher 5 and Cypher 25 both accept it, and do not add a `CYPHER 25` prefix to a query. Customers run databases in both languages, and the tests of this repository run on Cypher 5 only.

## Which language a database uses

Neo4j stores the language in each database when it creates the database. The setting `db.query.default_language` applies only to new databases, so a database keeps its language when the setting or the Neo4j version changes.

| How the database was created | Language |
|---|---|
| With the Infrahub Helm charts, which do not set the language | Cypher 5 |
| By the backend tests, a Compose file of `python_testcontainers` or the development stack, which set `NEO4J_db_query_default__language` to `CYPHER_5` | Cypher 5 |
| With `docker-compose.yml`, which does not set the language, and the image `neo4j:2026.05.0` or later, because the configuration file in the image selects Cypher 25 | Cypher 25 |

Do not set the language in `docker-compose.yml`: it is the file that customers use.

A development database that was created without the setting keeps its language. To change it to Cypher 5, run this statement on the `system` database:

```cypher
ALTER DATABASE neo4j SET DEFAULT LANGUAGE CYPHER 5;
```

## Syntax that only Cypher 25 accepts

The tests refuse this syntax.

- `CALL` or `MATCH` directly after a write clause:

  ```cypher
  // ❌ Cypher 5: "A WITH clause is required between 'MERGE' and 'CALL'"
  MERGE (a:Example {uuid: $uuid})
  CALL (a) { SET a.checked = true }

  // ✅ Both languages
  MERGE (a:Example {uuid: $uuid})
  WITH a
  CALL (a) { SET a.checked = true }
  ```

  A query that joins several text fragments can hide this case: check the last clause of a fragment and the first clause of the next one.
- The clauses `LET` and `FILTER`: use `WITH` and `WHERE`.
- The `coll.*` functions: use a list comprehension, `reduce()` or `collect()`.

## Syntax that only Cypher 5 accepts

The tests do not refuse this syntax, so check it yourself.

```cypher
// ❌ Cypher 25: "Invalid input 'NODE' for m. Expected to be MAP"
SET n = m

// ✅ Both languages
SET n = properties(m)
```

The Neo4j documentation lists every [feature that Cypher 25 removed](https://neo4j.com/docs/cypher-manual/25/deprecations-additions-removals-compatibility/).

## Check a query in both languages

Run the query with `EXPLAIN`, which does not change data, once with each prefix:

```cypher
CYPHER 5 EXPLAIN MATCH (n:Node), (m:Node) SET n = properties(m);
CYPHER 25 EXPLAIN MATCH (n:Node), (m:Node) SET n = properties(m);
```
