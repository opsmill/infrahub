# Feature Specification: Reduce the Cost of GraphQL Field Resolution for List Queries

**Feature Branch**: None. This is exploration work, so it has no Jira or JPD ticket and no feature branch.

**Created**: 2026-12-12

**Status**: Draft

**Input**: A user asked how much faster Infrahub would be if it were rewritten in Rust. A profile of
read workflows against 1,000 `CoreGraphQLQuery` nodes
([profile.json](../draft-read-path-baseline/profile.json), method in
[draft-read-path-baseline/README.md](../draft-read-path-baseline/README.md)) showed that large list
reads spend 81-88% of wall time on Python CPU. This specification covers one part of that CPU time: the
resolution of GraphQL fields for list queries. This is exploration work, so it has no Jira or JPD
ticket. The code findings, the options, and the open decisions are in [research.md](research.md). The
result files and the scripts are in [measurements/README.md](measurements/README.md).

## Summary

**Problem.** A script, a generator, or a transform that reads 1,000 nodes with their peers in one
GraphQL query waits mainly for Python code on the API server, not for Neo4j. The first profile measured
1,645 ms of CPU time and 178 ms of Neo4j server time for such a request. Three causes are in the part of
the API server that turns the loaded data into the GraphQL response:

- The API server resolves the relationships of each node separately. For 1,000 nodes with one
  relationship of cardinality one and one relationship of cardinality many, the request makes 3,003
  asynchronous resolver calls and opens about 2,000 database sessions, although 10 database queries
  load all the data. This per-node work takes about 10% to 15% of the CPU time of the request.
- The API server prepares the same peer again for each node that has it. In the measured request, 29
  distinct tags are prepared 2,895 times. In a test, preparing each distinct peer once lowered the CPU
  time of the request by about 9%. The test rounds differ by more than that, so the figure is
  indicative.
- The first profile did not measure the cost that a real request has. It used the same request context
  for every run, so the peers were loaded during the first run and read from memory afterwards. A
  request with a new context runs 10 database queries instead of 5 and uses 1.3 to 1.6 times the CPU
  time.

For a list with attributes only, field resolution takes about 3% of the CPU time. The larger costs of
that request are the construction of nodes and the Neo4j driver, which other specifications cover.

**What is needed.**

- A list query that returns nodes with their peers uses at least 15% less CPU time on the API server.
- Every response stays the same: data, errors, permissions, and the behaviour of fragments, aliases,
  and directives.
- A list with attributes only and a page of 50 nodes do not become slower.
- A repeatable measurement of list queries that uses a new request context for each request, so that
  the result represents a real request.

**Not decided yet.**

- Whether a new dependency, a Rust build toolchain, or an upgrade of graphql-core is acceptable. The
  research does not recommend any of them for this work.
- Whether the tracing spans that the API server creates for each relationship of each node must stay.
- Whether the content of the `errors` list may change when the API server cannot read a relationship
  for the whole list.
- Whether this specification or the specification about node construction covers the repeated
  preparation of the same peer.
- The final target figure. The figures in this document come from one shared 4-CPU container, Python
  3.13, and no HTTP layer. See [Assumptions](#assumptions).

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Read a list of nodes with their peers in one request (Priority: P1)

An automation engineer runs a script, a generator, or a transform that reads every node of a kind
together with its peers, for example every device with its site and its tags. The query has no `limit`,
or the stored GraphQL query of an artifact definition or a generator reads the whole list. The engineer
waits for the response, and other requests to the same API server wait while the API server uses the
CPU. A network engineer who views a list page in the web interface makes the same kind of request for
40 to 200 nodes.

**Why this priority**: This is the request where field resolution costs the most. The research measured
about 14% of the CPU time of the request in the GraphQL execution library and asyncio, about 5% more in
per-node work of the relationship resolvers, and about 9% in repeated preparation of the same peers.

**Independent Test**: Load 1,000 nodes of a kind where each node has one peer on a relationship of
cardinality one and three peers on a relationship of cardinality many. Send the list query with both
relationships, with a new request context for each request. Compare the CPU time of the API server per
request with the baseline measured in the same session.

**Acceptance Scenarios**:

1. **Given** a branch with 1,000 nodes that each have one peer on a relationship of cardinality one and
   three peers on a relationship of cardinality many, **When** a client requests the list with both
   relationships in one GraphQL query, **Then** the API server uses at least 15% less CPU time for the
   request than the baseline measured in the same environment.
2. **Given** the same query, **When** the number of nodes grows from 50 to 1,000, **Then** the number of
   database queries of the request stays the same. Today it is 10 for both sizes.
3. **Given** a list where many nodes have the same peer, **When** a client requests the list with that
   peer, **Then** the API server prepares each distinct peer once for the request.
4. **Given** a list page of 40 to 200 nodes with peers, **When** a user views the page in the web
   interface, **Then** the CPU time of the request is not higher than the baseline.

---

### User Story 2 - Receive the same response as before (Priority: P1)

A team has scripts, generators, transforms, and stored GraphQL queries that read lists. After the
upgrade, each query returns the same response as before. The team does not change any query.

**Why this priority**: The GraphQL API is the main public contract of Infrahub. A faster response that
differs from the previous one breaks the customer's automation.

**Independent Test**: Run a fixed set of list queries against the same data before and after the change
and compare the `data` and `errors` of every response.

**Acceptance Scenarios**:

1. **Given** a list query that uses fragments, inline fragments on a generic kind, aliases, `@skip`,
   `@include`, `@expand`, variables, and `__typename`, **When** a client sends it before and after the
   change, **Then** the `data` of both responses is the same.
2. **Given** a list query where the API server cannot read a relationship of one node, **When** a client
   sends it, **Then** the response contains the other nodes, the entry of the affected node is `null`,
   and the `errors` list contains one entry with the path of the failed field and the `code`,
   `http_status`, and `data` extensions. This is the behaviour today.
3. **Given** an account that is not allowed to view a kind that the query reads, **When** the account
   sends the query, **Then** the API server refuses the query as it does today.
4. **Given** two branches with different schemas, **When** a client sends a list query to each branch,
   **Then** each response follows the schema of its branch.
5. **Given** a stored GraphQL query that a generator or an artifact definition uses, **When** Infrahub
   runs it, **Then** Infrahub records the same identifiers of the nodes and peers that the query
   returned as it does today.

---

### User Story 3 - Export every node of a kind and view one page (Priority: P2)

A script exports every node of a kind with its attributes only. A user views one page of 50 nodes.
Neither request becomes slower.

**Why this priority**: Field resolution takes about 3% of the CPU time of a list with attributes only,
so the gain is small. The risk is that a change for lists with peers makes these frequent requests
slower.

**Independent Test**: Measure the list of 1,000 nodes with attributes only and the page of 50 nodes
before and after the change, in the same session.

**Acceptance Scenarios**:

1. **Given** 1,000 nodes of a kind, **When** a client requests the list with attributes only, **Then**
   the CPU time of the request is not higher than the baseline.
2. **Given** the same kind, **When** a client requests a page of 50 nodes, **Then** the CPU time of the
   request is not higher than the baseline.
3. **Given** either request, **When** it runs, **Then** it makes 4 database queries, as today.

---

### User Story 4 - Compare the cost of a list query between two versions (Priority: P3)

An OpsMill engineer who changes the API server, or an operator who evaluates an upgrade, measures a list
query on two versions and compares the results. The measurement represents a real request.

**Why this priority**: The first profile reused one request context for every run and did not measure
the loading of the peers. Without a measurement that represents a real request, the gain of this work
cannot be checked and a later regression is not detected.

**Independent Test**: Run the measurement twice on the same version and on the same machine. Check that
each run reports the same number of database queries and rows, and that the number of database queries
is the number of a request with a new context.

**Acceptance Scenarios**:

1. **Given** the measurement of the list with peers, **When** it runs, **Then** each measured request
   uses a new request context, and the request makes 10 database queries, not 5.
2. **Given** a finished measurement, **When** the engineer views the result, **Then** it shows the CPU
   time per request, the Neo4j server time, the number of database queries, the number of rows, the
   Python version, the event loop, and the number of nodes.
3. **Given** two versions, **When** the engineer compares them, **Then** the measurement runs both in
   alternating rounds in the same session, so that other load on the machine affects both.

---

### Edge Cases

- The API server cannot read a relationship for the whole list, for example because the database query
  fails. Today every node whose relationship failed becomes `null` and the `errors` list contains one
  entry per node. Whether one entry for the list is acceptable is not decided.
- A query requests the same relationship twice with aliases and different filters. Each alias returns
  the peers that match its own filter.
- A query passes `limit`, `offset`, `order`, a filter, or `include_descendants` to a relationship of
  cardinality many. Today the API server reads the peers of each node with a separate database query
  when `limit` or `offset` is set, and reads the descendants of each node with a separate database
  query when `include_descendants` is set.
- A query requests `count` on a relationship of cardinality many. Today the API server counts the peers
  of each node with a separate database query.
- A query requests relationship properties or relationship metadata on a relationship of cardinality
  one. Today the API server reads the peer of each node with a separate database query.
- A query requests only the `id` of the peer on a relationship of cardinality one. Today the API server
  answers from the data of the node and does not load the peer.
- The peer kind is a generic. The response uses the concrete kind of each peer, and inline fragments on
  a concrete kind apply to the peers of that kind only.
- A query requests `source`, `owner`, or `updated_by` of an attribute. The API server resolves these
  fields for each attribute of each node.
- A query requests the ancestors or descendants of hierarchical nodes, or reads `BuiltinIPAddress` or
  `BuiltinIPPrefix`, which use a separate list resolver.
- A query uses `@expand`. The API server changes the query document during the request and does not
  reuse the parsed document of an earlier request.
- A query repeats the same top-level field. The API server resolves it once with the fields of both
  selections.
- An attribute value needs conversion for the response, for example a date and time, a large number, a
  list, or a JSON value.
- A node kind has a relationship named `count` or `edges`. The default resolver of the paginated types
  reads the relationship names of the kind. Whether any schema has such a relationship is not known.
- A query reads a branch at a time in the past, when the schema of the branch was different.
- A mutation returns the changed node with its peers. Mutations are out of scope, but they use the same
  relationship resolvers.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: For the same query, variables, branch, time, and account, a list query MUST return the
  same `data` as before the change.
- **FR-002**: The response MUST keep the error format of today: an `errors` list where each entry has
  `message`, `locations`, `path`, and the `code`, `http_status`, and `data` extensions.
- **FR-003**: When the API server cannot resolve a field of one node, the response MUST still contain
  the nodes that it could resolve, as today.
- **FR-004**: A list query MUST follow the schema of the branch that it reads, including a schema that
  a user changed on that branch only.
- **FR-005**: Permission checks MUST give the same result as today: the checks before the query runs,
  the `permissions` field of a list, and the `permissions` field of an attribute.
- **FR-006**: Fragments, inline fragments, aliases, variables, `__typename`, `@skip`, `@include`, and
  `@expand` MUST behave as today.
- **FR-007**: The number of database queries of a list query with peers MUST NOT grow with the number
  of nodes in the list, for the query forms where it does not grow today.
- **FR-008**: When several nodes of a list have the same peer, the API server MUST prepare that peer
  once for the request. [NEEDS CLARIFICATION: this specification or the specification about node
  construction covers this requirement.]
- **FR-009**: Infrahub MUST record the identifiers of the nodes and peers that a stored GraphQL query
  returned, as today.
- **FR-010**: Every way to run a GraphQL query MUST get the same behaviour: the `/graphql` endpoint,
  stored GraphQL queries, transforms, actions, and subscriptions.
- **FR-011**: A list query with attributes only and a page of 50 nodes MUST NOT use more CPU time than
  before the change.
- **FR-012**: The work MUST NOT change the GraphQL schema that clients view.
- **FR-013**: The repository MUST contain a repeatable measurement of list queries that uses a new
  request context for each request and reports the CPU time per request, the Neo4j server time, the
  number of database queries, and the number of rows.
- **FR-014**: The tracing data of a list query MUST [NEEDS CLARIFICATION: keep one span for each
  relationship of each node as today, or one span for each relationship of the list].
- **FR-015**: When the API server cannot read a relationship for the whole list, the `errors` list MUST
  [NEEDS CLARIFICATION: hold one entry per node as today, or one entry for the list].

### Key Entities

- **List query**: A GraphQL query on the top-level field of a kind. It returns `count` and `edges`, and
  each edge contains one node with the attributes and relationships that the client requested.
- **Peer**: The node at the other end of a relationship. A relationship of cardinality one has at most
  one peer. A relationship of cardinality many has a list of peers.
- **Request context**: The data that the API server creates for one GraphQL request: the branch, the
  time, the account, the permissions, and the peers that it already loaded during the request.
- **Baseline**: The measurement of a list query before the change, taken in the same environment and in
  the same session as the measurement after the change.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: For a list of 1,000 nodes with one relationship of cardinality one and one relationship
  of cardinality many, with a new request context for each request, the CPU time of the API server per
  request is at least 15% lower than the baseline. The research estimates a gain of 15% to 24%.
- **SC-002**: For the same query, the request makes at most 10 database queries, for 50 nodes and for
  1,000 nodes.
- **SC-003**: For the same query and the data of the measurement, the API server prepares each distinct
  node once: about 1,039 preparations for a request instead of about 3,900. This criterion applies only
  if FR-008 stays in this specification.
- **SC-004**: For a list of 1,000 nodes with attributes only, and for a page of 50 nodes, the CPU time
  per request is not higher than the baseline by more than the variation between rounds of the
  measurement. Both requests make 4 database queries.
- **SC-005**: For a fixed set of list queries that covers every item of FR-006 and every edge case of
  this specification, 100% of the responses have the same `data` and the same `errors` before and
  after the change, except where FR-015 allows a difference.
- **SC-006**: The measurement of FR-013 reports 10 database queries for the list with peers, which
  shows that each request loads the peers.

## Assumptions

- The figures come from one run on a 4-CPU cloud container with Neo4j in a local container. Two other
  benchmarks ran on the same CPUs at the same time. Absolute times are indicative. The success criteria
  compare two measurements taken in the same session.
- The measurements ran on Python 3.13. The repository targets Python 3.14. The effect of Python 3.14 on
  these figures is not known.
- The database measurements ran on the default asyncio event loop. A replay without the database gave
  similar figures on uvloop. Which event loop a production API server uses was not verified.
- The measurements called the GraphQL execution library directly. They do not include the HTTP layer,
  authentication, the loading of permissions, the permission checks, or the ASGI middleware. The
  research timed the parsing, validation, and analysis of the query and the JSON encoding of the
  response separately: together they take less than 1% of the CPU time of a list of 1,000 nodes.
- The data has one branch with no history. The cost on a branch with many changes is not known.
- The tests ran without tracing. With tracing enabled, the API server records one span for each
  relationship of each node. The cost of these spans is not measured.
- The construction of nodes and the Neo4j driver are out of scope. Other specifications cover them.
- Mutations and subscriptions are out of scope. They MUST keep working (FR-010).
- This is exploration work, so it has no Jira or JPD ticket.
