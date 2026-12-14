# Feature Specification: Less API server CPU time to build nodes in list reads

**Feature Branch**: None. This is exploration work, so it has no Jira or JPD ticket and no feature branch.

**Created**: 2026-12-12

**Status**: Draft

**Input**: User description: research "the cost of building node, attribute and relationship objects in `backend/infrahub/core` from query results" and write "the specification needed to rewrite or optimize it". This is exploration work, so it has no Jira or JPD ticket.

The code findings, the measurements, the options compared, and the open decisions are in [research.md](research.md).

## User Scenarios & Testing *(mandatory)*

### User Story 1 - View a list of 1,000 nodes with selected attributes (Priority: P1)

A user requests the list of a kind that has 1,000 nodes through the GraphQL API. The request names the node `id`, the display label, and two attributes. The user waits for the complete response before they can read, filter, or export the list.

**Why this priority**: In the baseline measurement this request took 1,149 ms. 932 ms of that time was Python CPU time in the API server and 236 ms was Neo4j server time ([the baseline results](../draft-read-path-baseline/profile.json)). The wait therefore depends mostly on the work the API server does for each node. For each node, the API server builds all 9 attributes and all 5 relationship managers that the kind defines, although the request names 2 attributes and no relationship ([research.md](research.md#fields-a-graphql-list-reads-compared-with-what-is-built)). This request has the largest measured gain of the three list reads.

**Independent Test**: Request the list of 1,000 `CoreGraphQLQuery` nodes with the measurement harness before and after the change, on the same machine and in the same session. Compare the Python CPU time per request and the content of the response.

**Acceptance Scenarios**:

1. **Given** a branch that has 1,000 nodes of one kind, **When** a user requests the list with the `id`, the display label, and two attributes, **Then** the response has the same nodes, in the same order, with the same values as before the change.
2. **Given** the same request, **When** the Python CPU time per request is measured before and after the change, **Then** the time after the change is at least 30% lower.
3. **Given** a request for one page of 50 nodes with the same fields, **When** the Python CPU time and the total time per request are measured before and after the change, **Then** neither time is higher after the change.

---

### User Story 2 - View a list of 1,000 nodes with their peers (Priority: P2)

A user requests the list of a kind that has 1,000 nodes and, for each node, the peer of a one-peer relationship and the peers of a many-peer relationship. In the measured request, each `CoreGraphQLQuery` node comes with its repository and its tags.

**Why this priority**: In the baseline measurement this request took 1,914 ms, of which 1,645 ms was Python CPU time and 178 ms was Neo4j server time ([the baseline results](../draft-read-path-baseline/profile.json)). The API server builds a node for each peer in the same way as it builds the nodes of the list, so the cost of User Story 1 applies to the list and to the peers. The priority is lower than User Story 1 because no measurement of a changed version exists for this request ([research.md](research.md#what-was-measured-and-how)).

**Independent Test**: Request the list of 1,000 `CoreGraphQLQuery` nodes with the `repository` and `tags` relationships, before and after the change, on the same machine and in the same session. Compare the Python CPU time per request and the content of the response.

**Acceptance Scenarios**:

1. **Given** a branch that has 1,000 nodes that each have one repository and several tags, **When** a user requests the list with these peers, **Then** the response has the same nodes and the same peers, in the same order, with the same values as before the change.
2. **Given** the same request, **When** the Python CPU time per request is measured before and after the change, **Then** the time after the change is at least 15% lower.

---

### User Story 3 - Read every node of a kind with all attributes (Priority: P3)

A user starts an operation in which the backend reads every node of a kind with all attributes. The backend calls `NodeManager.query` without a list of fields for this read. `NodeManager.query` is called from 44 modules under `backend/infrahub` ([research.md](research.md#callers-of-the-node-read-methods)). Which of these operations read 1,000 nodes or more in a customer deployment is not known.

**Why this priority**: In the baseline measurement this read took 2,466 ms for 1,000 nodes, of which 2,177 ms was Python CPU time and 462 ms was Neo4j server time ([the baseline results](../draft-read-path-baseline/profile.json)). It is the slowest of the three reads. The priority is the lowest because the read returns every attribute, so less work can be avoided, and the measured gain of the tested changes is within the variation of the measurement ([research.md](research.md#measured-effect-of-each-tested-change-on-a-whole-request)).

**Independent Test**: Call `NodeManager.query` for 1,000 `CoreGraphQLQuery` nodes without a list of fields, before and after the change, on the same machine and in the same session. Compare the Python CPU time per call and the attributes of the returned nodes.

**Acceptance Scenarios**:

1. **Given** a branch that has 1,000 nodes of one kind, **When** the backend reads every node of the kind with all attributes, **Then** each returned node has the same attributes, values, node properties, and relationship managers as before the change.
2. **Given** the same read, **When** the Python CPU time per call is measured before and after the change, **Then** the time after the change is at least 10% lower.

---

### User Story 4 - Create, update, and delete nodes with no change in behavior (Priority: P1)

A user creates, updates, or deletes a node, merges a branch, or runs any other operation that reads nodes and then changes them. These operations use the same node, attribute, and relationship classes as the list reads.

**Why this priority**: The node, attribute, and relationship classes are used across the backend and its tests ([research.md](research.md#behavior-that-a-rewrite-must-preserve)). A faster list read that changes what these operations receive would return wrong data or fail. This story has the same priority as User Story 1 because the change of User Story 1 cannot be released without it.

**Independent Test**: Run the existing backend test suites before and after the change, without changing any assertion.

**Acceptance Scenarios**:

1. **Given** a node read from the database, **When** a user updates one attribute and saves the node, **Then** the stored node and the response are the same as before the change.
2. **Given** a node returned by a list read that named only some fields, **When** backend code reads a relationship that the request did not name, **Then** the backend reads the peers from the database, as it does before the change.
3. **Given** the existing backend test suites, **When** they run after the change, **Then** they pass without any change to their assertions.

---

### Edge Cases

- What happens when backend code reads an attribute that the list read did not name? Before the change, the node has every attribute of the kind, and an attribute that the read did not name has the default value of the schema, with `is_default` set to true. The behavior after the change is an open decision ([research.md](research.md#open-decisions)).
- What happens when a list has nodes of a kind that has its own node class? Seven kinds have one, for example `BuiltinIPPrefix` and `CoreNumberPool`, and some of these classes add fields to the response. The response for these kinds must not change.
- What happens when a user requests the list of a generic kind? The list has nodes of several kinds. Each node must be built from the schema of its own kind.
- What happens when a node has no schema on the branch? The read must fail with the same `SchemaNotFoundError` as before the change.
- What happens when a stored value does not pass the validation of the schema? Before the change, the read of that node fails with a `ValidationError`. The behavior after the change must be the same.
- What happens when the stored display label is empty, or when the kind defines no display label? The response must have the same display label as before the change.
- What happens when a profile provides the value of an attribute? The response must report `is_from_profile` and the profile as the source, as before the change.
- What happens when the request names node properties or metadata of an attribute, such as `source`, `owner`, `is_protected`, `updated_at`, or `updated_by`? The response must have the same values as before the change.
- What happens when the read uses a branch other than the default branch, a time in the past, or the option to read across branches? The response must have the same nodes and values as before the change.
- What happens when the request names an attribute of kind `HashedPassword` or `Password` and the caller asks to hide sensitive values? The response must hide the value, as before the change.
- What happens when backend code changes and saves a node that a list read returned? The save must store the same data as before the change.
- What happens when a list has 50 nodes or fewer? In the baseline measurement the Neo4j server time is 81 ms of the 139 ms total for a page of 50 nodes, so the gain is expected to be small. The request must not become slower.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: A list read MUST return the same nodes, in the same order, with the same fields and values as before the change, for the same request, branch, and time.
- **FR-002**: The Python CPU time that the API server spends to build the nodes of a list read MUST decrease by the amounts in the success criteria.
- **FR-003**: The Python CPU time to build one node MUST depend on the fields that the request names. A request that names 2 of the 9 attributes of a kind MUST take less CPU time per node than a request that names all 9.
- **FR-004**: A list read MUST NOT repeat for each node the work whose result depends only on the schema of the kind or on the request. [research.md](research.md#work-repeated-for-each-node-that-depends-only-on-the-schema-or-on-the-request) lists this work.
- **FR-005**: A node that a `NodeManager` read returns to backend code MUST keep the attributes and methods that [research.md](research.md#behavior-that-a-rewrite-must-preserve) lists.
- **FR-006**: Operations that create, update, save, or delete a node MUST store the same data and return the same responses as before the change.
- **FR-007**: A read MUST fail with the same error as before the change when a node has no schema on the branch, or when a stored value does not pass the validation of the schema.
- **FR-008**: The change MUST NOT alter the GraphQL schema, the REST API, the database schema, or the stored data, and MUST NOT need a migration.
- **FR-009**: A list read MUST NOT run more Neo4j queries, or return more rows from Neo4j, than before the change.
- **FR-010**: The memory that the API server uses for each node of a list read MUST NOT increase.
- **FR-011**: The repository MUST have a benchmark that measures the three list reads of User Stories 1 to 3 for 1,000 nodes, so that a later change that makes them slower is detected. The existing benchmark in `backend/tests/benchmark/test_graphql_query.py` loads 250 nodes.
- **FR-012**: The change MUST NOT add a dependency or a build toolchain. [NEEDS CLARIFICATION: adding a Rust extension is an open decision in [research.md](research.md#open-decisions). This requirement applies until that decision is made.]
- **FR-013**: The behavior when backend code reads an attribute that the list read did not name MUST be defined. [NEEDS CLARIFICATION: keep the default value of the schema, as before the change, read the stored value when code first reads the attribute, or fail. See [research.md](research.md#open-decisions).]

### Key Entities

- **Node**: One item of a kind, for example one `CoreGraphQLQuery`. A list read returns one node for each item. A node has its attributes, its relationship managers, its display label, and its human-friendly ID.
- **Attribute**: One named value of a node, for example `name`. An attribute has the value, the flags `is_default` and `is_from_profile`, the node properties, and the metadata.
- **Node property**: Data attached to an attribute or to a relationship: the `source`, the `owner`, and the `is_protected` flag.
- **Relationship manager**: The part of a node that keeps the relationships of one name, for example `tags`. It reads the peers from the database when backend code first reads them.
- **Peer**: The node at the other end of a relationship.
- **Display label and human-friendly ID**: Two values that are computed from the fields of a node and stored as attributes of the node.
- **List read**: A request for the nodes of one kind. The request names the fields to return, or names none and returns every attribute.

## Success Criteria *(mandatory)*

### Measurable Outcomes

Each criterion compares a measurement before the change with a measurement after the change, made with the same harness and the same data, on the same machine, and in the same session. The recorded baseline figures come from [the baseline results](../draft-read-path-baseline/profile.json). They depend on the machine, so they are a reference and not a target.

- **SC-001**: For a GraphQL list of 1,000 nodes with the `id`, the display label, and two attributes, the Python CPU time per request is at least 30% lower than before the change. Recorded baseline: 932 ms.
- **SC-002**: For a GraphQL list of 1,000 nodes with a one-peer and a many-peer relationship, the Python CPU time per request is at least 15% lower than before the change. Recorded baseline: 1,645 ms.
- **SC-003**: For a `NodeManager.query` read of 1,000 nodes with all attributes, the Python CPU time per call is at least 10% lower than before the change. Recorded baseline: 2,177 ms.
- **SC-004**: For a GraphQL page of 50 nodes, the Python CPU time and the total time per request are not higher than before the change. Recorded baseline: 45 ms of CPU time and 139 ms in total.
- **SC-005**: The responses to the GraphQL requests of SC-001, SC-002, and SC-004 are identical before and after the change.
- **SC-006**: The existing backend test suites pass without any change to their assertions.
- **SC-007**: The number of Neo4j queries and of rows per request is not higher than before the change. Recorded baseline: 4 queries and 5,001 rows for SC-001, 5 queries and 5,001 rows for SC-002, and 3 queries and 13,000 rows for SC-003.
- **SC-008**: The memory used for each node after a `NodeManager.query` read is not higher than before the change. Recorded baseline, measured on Python 3.13: about 17 kB per node with all attributes and about 13 kB per node when the read names two attributes.

## Assumptions

- The baseline comes from one run on a cloud container with 4 CPUs, with Neo4j in a local container. Absolute times on a customer deployment are not known.
- The virtual environment of the measurement uses Python 3.13. The repository targets Python 3.14. The times on Python 3.14 are not known.
- The Python garbage collector took 21% to 42% of the Python CPU time of the three reads on Python 3.13, in a test process that had about 740,000 tracked objects ([research.md](research.md#share-of-the-request-cpu-time-that-the-garbage-collector-takes)). Part of the gain of the tested changes comes from fewer collections. The share on Python 3.14 and in an API server process is not known, so the gain there can differ.
- The measurement uses the default asyncio event loop, not uvloop. The times with uvloop are not known.
- The measurement does not include the HTTP layer or the permission checks. Their cost is not part of this specification.
- The measurement uses one branch with no history. The times on a branch with history, or on a branch other than the default branch, are not known.
- The measurement uses one kind, `CoreGraphQLQuery`, with 9 attributes and 5 relationships. The times for a kind with more attributes or relationships are not known. The cost of the attributes and relationships that the request does not name grows with their number, so the gain is expected to be larger for such a kind. This is not measured.
- The threshold of SC-001 comes from measurements of test versions of the change, which lowered the Python CPU time by 43% to 71%. These measurements ran while other benchmarks used the same 4 CPUs. The thresholds of SC-002 and SC-003 are not based on a measured gain: no test version covers the request of SC-002, and the measured gain for the read of SC-003 is within the variation of the measurement. All three thresholds must be confirmed on Python 3.14, on a machine with no other load, before the plan is written.
- The time that the Neo4j driver, the asyncio standard library, and the GraphQL execution take is outside the scope of this specification.
- The number of nodes that the web interface requests for one page of a list is not verified in this research. The baseline includes a GraphQL page of 50 nodes.
