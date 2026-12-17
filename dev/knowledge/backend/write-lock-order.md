# Write Lock Order

> Part of: `dev/knowledge/backend/` | Related: [Neo4j Database Schema](database-schema.md#transaction-retry), [Query Pattern](query-pattern.md)

Lock the vertices that several write statements share in the same order in every statement. When
two transactions each wait for a lock that the other holds, Neo4j aborts one of them with
`DeadlockDetected`: the aborted statement fails, or `retry_db_transaction` logs the error and runs it
again after a delay. Run each write that owns its transaction through `retry_db_transaction`
([Transaction Retry](database-schema.md#transaction-retry)), deletions in batches of
`CALL { ... } IN TRANSACTIONS` included: a deadlock inside a batch raises the same retriable
`TransientError`, and the statement runs again.

## What takes a write lock

A transaction takes the write lock of a vertex when it sets or removes a property or a label on the
vertex, creates or deletes the vertex, or creates or deletes an edge of the vertex; an edge write
locks both ends of the edge. A read takes no lock. The transaction keeps each lock until it commits
or rolls back, so the order that counts is the order in which the transaction first writes each
vertex.

A `DETACH DELETE` of one vertex does not hold the lock of the vertex or of the other end of an edge
while it waits for the other one, so it does not deadlock with a statement that writes the two in
either order. Within a batch, it keeps the locks of the rows that it already deleted.

A statement writes in the order of its clauses: for one row, a `CALL` subquery writes every vertex
it writes before the next clause runs. Each batch of `CALL { ... } IN TRANSACTIONS` is a transaction
of its own, which keeps only the locks of its batch.

## Lock a parent before its children

Write a vertex before the vertices that hang from it.

```cypher
// ✅ the step, then its records, the order of every statement that ends a step
MATCH (step:SchemaChangeStep {uuid: $step_id})
SET step.status = $step_status
WITH step
CALL (step) {
    MATCH (step)-[:SCHEMA_STEP_HAS_MIGRATION]->(record:SchemaChangeMigration)
    SET record.status = $record_status
}

// ❌ the records, then the step: deadlocks with a statement that locks the step, then its records
MATCH (step:SchemaChangeStep {uuid: $step_id})-[:SCHEMA_STEP_HAS_MIGRATION]->(record:SchemaChangeMigration)
SET record.status = $record_status
WITH DISTINCT step
SET step.status = $step_status
```

## Lock a vertex before you read its status

To act on a status that another statement can change, take the lock of the vertex with a property
that the same statement sets and removes, then match the vertex again. Only the new match reads what
a statement that held the lock committed:

```cypher
MATCH (candidate:SchemaChangeStep {uuid: $step_id})
SET candidate._write_lock = true
REMOVE candidate._write_lock
WITH candidate.uuid AS locked_id
MATCH (step:SchemaChangeStep {uuid: locked_id})
WHERE step.status = $running_step_status
```

Take this lock in the place that the order of the vertices gives it: a lock taken to read a status is
still a lock.

## Check a new or changed write statement

- List the vertices the statement writes, in the order it first writes each of them.
- Find the other statements that write those labels, with `git grep` on the label names or their
  constants.
- Check that each two statements that write two of the same vertices write them in the same order.
  Include the statements of a flow that can still run while another operation ends, replaces or
  deletes its records.
- Follow the order that the domain documents, such as the order of the [schema change
  records](schema-change-recording.md#the-order-of-the-locks).
