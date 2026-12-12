# Feature Specification: Shorter result reading time when a user views or exports many nodes

**Feature Branch**: Not known. No Jira or JPD ticket exists for this work, and no feature branch has been named.

**Created**: 2026-12-12

**Status**: Draft

**Input**: User description: "Research the Neo4j driver's cost of reading rows, including the timers it sets on every socket read, and write the specification needed to rewrite or optimize it."

**Summary**: A user who views a list of 1,000 nodes, or a script that exports every node of a kind, waits mostly for the Infrahub process and not for the database: 81% to 88% of the time of a 1,000-node read is CPU time of the Infrahub process ([profile results](#sources)). Between 32% and 53% of the sampled time of these reads is the result reading step: receiving the rows that the database server returns and converting them into values ([research.md](research.md#share-of-each-part-in-the-cpu-time-of-one-large-read)). The time of this step must decrease for large reads, the data that the user receives must stay the same, and a database connection that stops responding must still be detected. Three points are not decided yet: which of the options in [research.md](research.md#options-compared) to build, whether a new dependency or a Rust build toolchain is acceptable, and the exact thresholds of the success criteria.

**Terms used in this document**:

- Row: one record that the database server returns for a query.
- Result reading step: the work that the Infrahub process does between the moment the database server sends a row and the moment the row is available to Infrahub as values. It covers receiving the bytes, splitting them into messages, decoding them, and building the row.
- Receive time limit: the number of seconds without any data from the database server after which the read ends with an error. The database server announces this limit when a connection opens. With the measured Neo4j server the limit was 120 seconds ([research.md](research.md#the-database-server-announces-the-timeout-and-no-infrahub-setting-controls-it)).

## User Scenarios & Testing *(mandatory)*

### User Story 1 - A script exports every node of a kind with all attributes (Priority: P1)

An automation engineer runs a script, a generator, or a transformation that reads every node of a kind with all its attributes, for example all 1,000 `CoreGraphQLQuery` nodes of a branch. The next step of their automation starts only when the read is complete.

**Why this priority**: This is the read with the highest measured cost per node. Reading 1,000 nodes with all attributes took 2,466 ms, of which 2,177 ms was CPU time of the Infrahub process and 462 ms was database server time. One query, the attribute read, took 1,710 ms for 421 ms of database server time ([profile results](#sources)). In the measurements of this research it returned 11,000 of the 13,000 rows ([research.md](research.md#results-in-the-infrahub-workflows)), and the result reading step was 48% to 53% of the sampled time of this read ([research.md](research.md#share-of-each-part-in-the-cpu-time-of-one-large-read)).

**Independent Test**: Load 1,000 nodes of one kind on one branch, read all of them with all attributes ten times, and compare the CPU time, the total time, and the returned node data with the same measurement taken before the change on the same machine.

**Acceptance Scenarios**:

1. **Given** a branch with 1,000 nodes of one kind, **When** a script reads all nodes of that kind with all attributes, **Then** every node, attribute value, and attribute property that the script receives is equal to what it received before the change.
2. **Given** the same branch, **When** the read is measured ten times before and after the change on the same machine, **Then** the CPU time and the total time per read are lower by at least the amounts in SC-001 and SC-002.
3. **Given** a branch that was created from the default branch and on which some attribute values were changed, **When** a script reads all nodes of the kind on that branch, **Then** the script receives the values of that branch, as it did before the change.

---

### User Story 2 - A user views a list of 1,000 nodes (Priority: P1)

A network engineer opens the list of a kind that has 1,000 nodes in the web interface, or sends a GraphQL query that returns the identifier, the display label, and some attribute values of all 1,000 nodes. They wait until the list is displayed or the response arrives.

**Why this priority**: Viewing a list is one of the most frequent reads. The GraphQL list of 1,000 nodes took 1,149 ms, of which 932 ms was CPU time of the Infrahub process and 236 ms was database server time ([profile results](#sources)). When the query selects the display label, the attribute read returns 3,000 rows that each hold four database nodes and three database relationships; when the query selects attribute values only, the same read returns 1,000 rows of plain values and the result reading step is shorter ([research.md](research.md#what-infrahub-controls-without-changing-the-driver)).

**Independent Test**: Load 1,000 nodes of one kind, request the list with identifier, display label, and two attribute values ten times, and compare the CPU time, the total time, and the GraphQL response with the same measurement taken before the change on the same machine.

**Acceptance Scenarios**:

1. **Given** a branch with 1,000 nodes of one kind, **When** a user requests the list with identifier, display label, and two attribute values, **Then** the GraphQL response is identical to the response before the change.
2. **Given** the same branch, **When** the request is measured ten times before and after the change on the same machine, **Then** the CPU time per request is lower by at least the amount in SC-003.
3. **Given** the same branch, **When** a user requests one page of 50 nodes, **Then** the request is not slower than before the change (SC-004).
4. **Given** the same branch, **When** a user requests the list with a one-peer relationship and a many-peer relationship, **Then** the GraphQL response is identical to the response before the change and the request is not slower than before the change (SC-004).

---

### User Story 3 - An operator relies on Infrahub to detect a database connection that stops responding (Priority: P1)

An operator runs Infrahub and a Neo4j database on separate hosts. When the database host stops responding, or a firewall drops the connection during a read without closing it, the operator expects the affected request to end with a database error after the receive time limit, and the user who sent the request to receive that error. The operator does not expect the request to wait without end.

**Why this priority**: The work that this specification reduces includes the check that enforces the receive time limit ([research.md](research.md#the-driver-sets-one-timer-for-every-socket-read)). A change that makes reads faster but removes the check would make a request wait without end when a connection fails. This story has the same priority as the first two because it limits how they can be delivered.

**Independent Test**: Start a read of a large result, stop the database server process from sending data without closing the connection (for example by pausing its container), and measure how long the request waits before it ends with an error.

**Acceptance Scenarios**:

1. **Given** a read in progress on a connection for which the database server announced a receive time limit, **When** the database server sends no data for longer than that limit, **Then** the request ends with an error no later than 10 seconds after the limit.
2. **Given** a query that needs more time than the receive time limit to return its first row, **When** the database server keeps signalling that the query is still running, **Then** the read does not end early and the user receives the rows.
3. **Given** a read that ended because of the receive time limit, **When** the next request arrives, **Then** Infrahub serves it on a working connection.

---

### User Story 4 - Several users read large lists at the same time (Priority: P2)

A platform administrator runs one Infrahub deployment for a team. While one user reads a large list, other users send requests to the same API server process. The administrator expects the server to complete more requests per minute after the change, because each large read uses less CPU time of the process.

**Why this priority**: The effect follows from the first two stories, but it was not measured. The profile measured one request at a time, without the HTTP layer and without permission checks ([profile limits](#assumptions)). How long other requests wait during a large read is not known.

**Independent Test**: Send the 1,000-node list request from several clients at the same time to one API server process and count the completed requests per minute, before and after the change on the same machine.

**Acceptance Scenarios**:

1. **Given** one API server process and eight clients that each request the 1,000-node list in a loop, **When** the completed requests per minute are counted before and after the change, **Then** the count after the change is not lower than before.

---

### Edge Cases

- A row is larger than the 65,535 bytes that one protocol chunk can hold, for example a node with a long text or JSON attribute: the user receives the complete value.
- A user cancels a request, or a client disconnects, while rows are being read: the connection returns to a usable state or is replaced, and the next request succeeds.
- The database server ends a query because it ran longer than the time limit that Infrahub set for that query: the user receives the same query timeout error as before the change.
- A read runs on the leader of the database cluster and its session expires, for example during a leader election: Infrahub runs the read again on a reader, as before the change.
- The same attribute has values on several branches, or was deleted on one branch: the user receives the value that belongs to the requested branch and time, as before the change. The profile used one branch with no history, so this case was not measured.
- A read requests metadata (source, owner, creation time, last update time) or reads nodes that use profiles or number pools: the user receives the same metadata as before the change.
- The result is small (one node, or a page of 50 nodes): the request is not slower than before the change.
- The result is ten times larger than the measured one (10,000 nodes): the memory that the Infrahub process uses during the read does not grow compared with before the change. The memory use of a read was not measured in this research.
- The database server is configured not to announce a receive time limit: reads work as before, and the improvement does not depend on this configuration.
- The deployment uses Memgraph instead of Neo4j: reads return the same data as before the change. Whether Memgraph announces a receive time limit is not known.
- The read runs in a task worker process and not in an API server process: the improvement applies to both. According to the code, the API server process uses uvloop and the task worker process uses the default asyncio loop ([research.md](research.md#the-cost-remains-under-uvloop)).

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: Every read MUST return the same rows, in the same order and with the same values, as before the change. This covers reads on the default branch, on other branches, at a past time, with metadata, and inside a transaction.
- **FR-002**: For the export of 1,000 nodes with all attributes, the time and the CPU time that the Infrahub process spends on the result reading step MUST be lower than before the change by at least the amounts in SC-001 and SC-002.
- **FR-003**: For the GraphQL list of 1,000 nodes with identifier, display label, and attribute values, the CPU time of the Infrahub process MUST be lower than before the change by at least the amount in SC-003.
- **FR-004**: A read of a small result MUST NOT be slower than before the change (SC-004).
- **FR-005**: When the database server announced a receive time limit and then sends no data for longer than that limit, the read MUST end with an error, as it does before the change. Which error the user receives today was not checked in this research.
- **FR-006**: A read MUST NOT end early while the database server signals that a long query is still running.
- **FR-007**: The user MUST receive query timeout errors and database unavailable errors in the same form as before the change, and a read whose session on the cluster leader expires MUST still run again on a reader.
- **FR-008**: The improvement MUST apply to reads in the API server process and to reads in the task worker process.
- **FR-009**: The improvement MUST work with the default settings of the database server. A customer who operates their own database MUST NOT have to change its configuration to benefit.
- **FR-010**: A customer who installs Infrahub from the published container images or Python packages MUST NOT need a compiler or other build tools on the host.
- **FR-011**: The memory that the Infrahub process uses during a read MUST NOT be higher than before the change for the same result.
- **FR-012**: A repeatable benchmark for the workflows of User Stories 1 and 2 MUST exist in the repository, so that the team can measure the gain and detect a later regression. The harness used for the first measurement is temporary and is not part of the repository.
- **FR-013**: Deployments that use Memgraph MUST keep working. [NEEDS CLARIFICATION: whether the time reduction must also apply to Memgraph, or only correct results are required.]

### Key Entities

- **Row**: One record returned by the database server for a query. A row holds plain values, or database nodes and relationships with all their properties.
- **Result reading step**: The work between the database server sending a row and the row being available to Infrahub as values. Its cost grows with the number of rows and with the number of database nodes and relationships in each row.
- **Export read**: The read of every node of a kind with all attributes. In the measurement it returned 13,000 rows for 1,000 nodes.
- **List read**: The GraphQL read of the nodes of a kind with selected fields. In the measurement it returned 5,001 rows for 1,000 nodes.
- **Receive time limit**: The time without data after which Infrahub ends a read. The database server announces it for each connection.

## Success Criteria *(mandatory)*

### Measurable Outcomes

The baseline figures come from one measurement of 1,000 `CoreGraphQLQuery` nodes ([profile results](#sources)), and are copied into [research.md](research.md#baseline-from-the-first-profile). Repeated rounds of the same measurement differed by up to 43% on the measurement machine ([research.md](research.md#limits-of-these-measurements)). For that reason each criterion compares a measurement before the change with a measurement after the change, taken one after the other on the same machine, with at least ten runs each. The percentages are the requirement. The millisecond values show what the percentage means for the first baseline and are indicative.

- **SC-001**: For the export of 1,000 nodes with all attributes, the time that the attribute read spends outside the database server is at least 50% lower. In the baseline this time was 1,289 ms (1,710 ms for the read minus 421 ms of database server time), so the target is 645 ms or less.
- **SC-002**: For the same export, the CPU time of the Infrahub process per read is at least 30% lower. In the baseline it was 2,177 ms, so the target is 1,524 ms or less.
- **SC-003**: For the GraphQL list of 1,000 nodes with identifier, display label, and two attribute values, the CPU time of the Infrahub process per request is at least 15% lower. In the baseline it was 932 ms, so the target is 792 ms or less.
- **SC-004**: The GraphQL page of 50 nodes (baseline 139 ms in total) and the GraphQL list of 1,000 nodes with one-peer and many-peer relationships (baseline 1,914 ms in total, 1,645 ms CPU) are not more than 5% slower than before the change.
- **SC-005**: The node data returned by the export, and the GraphQL responses of the three list requests, are identical before and after the change, and the existing backend tests pass without a change to an expected result.
- **SC-006**: A read on a connection that receives no data ends with an error no later than 10 seconds after the receive time limit that the database server announced (130 seconds with the measured Neo4j server).
- **SC-007**: SC-001 to SC-004 hold in a measurement on the event loop of the API server process and in a measurement on the event loop of the task worker process.
- **SC-008**: The memory that the Infrahub process uses at the end of the export read, before it releases the result, is not higher than before the change. The baseline value is not known and must be measured first.

How the thresholds of SC-001 to SC-003 were derived, and which option reaches them, is in [research.md](research.md#recommendation). The thresholds are proposals and are listed there as an open decision.

## Assumptions

- The profile that provides the baseline has these limits, and all of them apply to the success criteria:
  - It is one measurement on a cloud container with four CPUs.
  - Neo4j ran in a container on the same machine, so the network between Infrahub and the database added almost no delay.
  - The virtual environment used Python 3.13, while the repository targets Python 3.14. The cost of the result reading step on Python 3.14 is not known.
  - The profile ran on the default asyncio event loop. The API server process runs on uvloop. The measurements in [research.md](research.md#the-cost-remains-under-uvloop) show that the cost of the result reading step is about the same on both loops, but the share of asyncio in a complete API request on uvloop is not known.
  - The profile had no HTTP layer and no permission checks, so the share of the result reading step in a complete API request is lower than in the profile. How much lower is not known.
  - The data set had one branch and no history. Reads on a branch with history return more rows per node. Their cost is not known.
- The measurements of this research ran while other benchmarks used the same four CPUs. Ratios between variants are more reliable than absolute times.
- The work that turns rows into Infrahub nodes, attributes, and GraphQL responses is outside this specification. It is covered by other specifications. A change to the content of a row affects that work too, so the two changes must be planned together.
- The time that the database server needs to compute a query is outside this specification.
- Write operations are outside this specification. The profile measured one write workflow (creating 20 tag nodes) and it spent most of its time waiting for the database.
- Which customer actions read 1,000 or more nodes with all attributes was not listed.
- The baseline of the GraphQL list with relationships used one request context for every run, so its figures are lower than the cost of a real request ([baseline limits](../draft-read-path-baseline/README.md#limits-of-the-baseline-run)). SC-004 compares two measurements taken the same way, so this does not change the criterion.
- Adding a dependency or a Rust build toolchain needs a decision by the maintainers before any work that depends on it starts. The decision is open ([research.md](research.md#open-decisions)).
- The Neo4j driver stays the component that manages connections, sessions, transactions, routing, and errors, unless the maintainers decide otherwise.

## Sources

- Results of the baseline profile: [../draft-read-path-baseline/profile.json](../draft-read-path-baseline/profile.json).
- Harness, method, and limits of the baseline profile: [../draft-read-path-baseline/README.md](../draft-read-path-baseline/README.md).
- Code findings, measurements of this research, options, and open decisions: [research.md](research.md).
- Result files and scripts of this research: [measurements/README.md](measurements/README.md).
