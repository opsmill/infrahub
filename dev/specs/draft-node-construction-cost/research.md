# Research: cost of building nodes from query results in list reads

**Feature**: draft-node-construction-cost

**Date**: 2026-12-12

**Branch**: Not known. No branch exists for this work.

**Ticket**: None. This is exploration work, so it has no Jira or JPD ticket.

**Code read at**: commit `6368701`. Every reference to code names the file and the symbol, and was checked against that commit.

## Problem, what is needed, and what is not decided

A user who requests a list of 1,000 nodes waits mostly for Python CPU time in the API server, not for Neo4j. In the baseline measurement, a GraphQL list of 1,000 nodes with two attributes took 1,149 ms, of which 932 ms was Python CPU time.

Three causes are verified:

- For each node, the API server builds every attribute and every relationship manager that the kind defines. The request names only some of them. With 2 of 9 attributes named, a build that skips the fields that are not named lowers the CPU time of the request by 43%.
- When the request names `display_label`, the API server does not use the read that returns one row for each node, although that read exists. It reads one row for each attribute instead. With that read in use, the CPU time of the request is 53% lower and the response is identical.
- Each node produces more than 100 Python objects, and these objects are part of reference cycles. The Python garbage collector took 21% to 42% of the Python CPU time of the three reads. Most of that time is in full collections, which the reads of 1,000 nodes trigger. This was measured on Python 3.13, in a test process that had about 740,000 tracked objects. The container image uses Python 3.14. The share on Python 3.14 and in an API server is not known.

What is needed: a list read that builds only what the request names, that reads one row for each node where that is possible, and that does not repeat for each node the work that depends only on the schema. These three changes together lowered the CPU time of the measured request by 71% in a test version, with an identical response. They need no new dependency. Part of this gain comes from fewer runs of the garbage collector, so it depends on the Python version and on the process.

What is not decided:

- Whether to add a Rust extension and its build toolchain. This research does not recommend it as a first step.
- What a node must return for an attribute that the read did not name.
- Whether to change the settings of the garbage collector for the API server.
- Whether to build a second, read-only form of a node for GraphQL list reads.

The section [Open decisions](#open-decisions) has the details.

## What was measured and how

### Baseline that this research received

The baseline was measured before this research, with the [baseline harness](../draft-read-path-baseline/README.md). The results are in [profile.json](../draft-read-path-baseline/profile.json). The data is 1,000 `CoreGraphQLQuery` nodes. Averages for each run:

| Read | Total | Python CPU | Neo4j server | Queries | Rows |
|------|-------|------------|--------------|---------|------|
| GraphQL list of 1,000 nodes, `id`, display label, and two attributes | 1,149 ms | 932 ms | 236 ms | 4 | 5,001 |
| GraphQL list of 1,000 nodes with a one-peer and a many-peer relationship | 1,914 ms | 1,645 ms | 178 ms | 5 | 5,001 |
| `NodeManager.query` for 1,000 nodes with all attributes | 2,466 ms | 2,177 ms | 462 ms | 3 | 13,000 |
| GraphQL page of 50 nodes | 139 ms | 45 ms | 81 ms | 4 | 251 |

### Measurements that this research added

This research copied the harness to `backend/tests/benchmark/` under a temporary name, extended the copy, ran it, and deleted it. The command, from the root of the repository, was:

```bash
PROFILE_OUTPUT=<path of a JSON file> PROFILE_NBR_NODES=1000 INFRAHUB_LOG_LEVEL=CRITICAL \
  uv run --with pyinstrument pytest -q backend/tests/benchmark/<temporary file> --dist=no -p no:cacheprovider
```

The copy made no change to production code. A test version of a change replaced one method for the time of one measurement, with `monkeypatch`. The outputs are in [measurements/](measurements/README.md). The call trees are not kept, because each one is larger than 100 kB, so this document repeats every figure that it uses from them.

| Output file | What it contains |
|-------------|---------------|
| `full.json` | The objects that stay in memory for each node, the share of the sampled time for each function with its callers, and a first series of whole requests with test versions of changes |
| `tree_*.txt` (not kept) | The call tree of pyinstrument for the three reads |
| `micro.json` | The CPU time of each step alone, for 1,000 nodes, and the number of `deepcopy` calls with their callers |
| `whole.json` | The CPU time of whole requests with test versions of changes, 7 rounds, and a check that each response is identical to the response before the change |
| `gc.json` | The CPU time inside the garbage collector for each request, with three settings of the garbage collector, 7 rounds, and a count of the nodes that stay in memory after the caller releases them |
| `gc_generation.json` | The CPU time inside the garbage collector for each generation, 6 rounds |
| [`measurements/README.md`](measurements/README.md) | The source of the extended copy of the harness |

### Limits of these measurements

The limits of the baseline apply to every figure in this document:

- One machine: a cloud container with 4 CPUs, with Neo4j in a local container.
- Python 3.13 in the virtual environment. The repository targets Python 3.14, and the container image uses Python 3.14 ([`development/Dockerfile`][dockerfile], `PYTHON_VER`).
- The default asyncio event loop, not uvloop.
- No HTTP layer and no permission checks.
- One branch with no history.
- One kind, `CoreGraphQLQuery`, with 9 attributes and 5 relationships.

The measurements that this research added have one more limit. Two other benchmarks used the same 4 CPUs at the same time. The CPU time of one request varied by up to 40% between two runs of the same code. For this reason:

- Every comparison ran the version before the change and the changed versions one after the other in the same round, for 6 or 7 rounds.
- This document reports the median and the lowest value, and calls a result "within the variation" when the ranges of the two versions overlap.
- Shares and ratios are more reliable than absolute times.

## Sequence from query rows to the nodes a caller receives

### Steps of a list read and what each step builds

[`manager.py::NodeManager.query`][manager] runs the query `node_get_list` to find the IDs of the nodes, then calls [`manager.py::NodeManager.get_many`][manager] with these IDs. `get_many` runs the steps below. The CPU times are for 1,000 nodes, each step alone, lowest of 7 runs (`micro.json`). The column "Two attributes" is the read of User Story 1: `id`, display label, and two attributes. The column "All attributes" is the read of User Story 3.

| Step | Code | Runs once for each | What it builds | Two attributes | All attributes |
|------|------|--------------------|----------------|----------------|----------------|
| Read the node rows | [`query/node.py::NodeListGetInfoQuery.get_nodes`][query-node] | Node | One `QueryResult` and one `NodeToProcess` with a list of labels. It looks up the schema for the labels of the node, in order, until one is the schema of a node kind | 21 ms | 21 ms |
| Wrap the attribute rows | [`query/__init__.py::Query.execute`][query] | Attribute row | One `QueryResult` for each row. Its constructor reads every relationship of the row three times to compute two scores and one flag | 53 ms | 104 ms |
| Group the rows and extract the data | [`query/node.py::NodeListGetAttributeQuery.get_attributes_group_by_node`][query-node] | Attribute row | One tuple and one dictionary to group the row, then one `AttributeFromDB` with a list of labels and two dictionaries | 48 ms | 190 ms |
| Build the node | [`node/__init__.py::Node.init`][node] and [`node/__init__.py::Node.load`][node] | Node | One `Node`, one attribute for each attribute of the kind, one relationship manager for each relationship of the kind, one `DisplayLabel`, and one `HumanFriendlyIdentifier` | 139 ms | 293 ms |
| Build the response | [`node/__init__.py::Node.to_graphql`][node] | Node | One dictionary for the node and one for each field that the request names | 13 ms | 37 ms |

The sum for "Two attributes" is 274 ms, which is about 29% of the 932 ms of Python CPU time of the baseline request. The rest is in the Neo4j driver, the asyncio standard library, and the GraphQL execution. Their detail is outside this research. Every part includes time in the garbage collector, and the number of objects that these steps build decides how often it runs. The section [Share of the request CPU time that the garbage collector takes](#share-of-the-request-cpu-time-that-the-garbage-collector-takes) has that measurement.

In the non-grouped read, the query `node_list_get_attribute` returns whole vertices and edges for each attribute row: the labels `n`, `a`, `av`, `r1`, `r2`, `is_from_profile`, `isp`, and `rel_isp` ([`query/node.py::NodeListGetAttributeQuery.query_init`][query-node]). The guideline in [query-pattern.md][query-pattern] is to return only the properties that are needed.

`get_many` can use a grouped read instead, which returns one row for each node with the values of the attributes collected in a list. [`grouped_attribute_read.py::GroupedAttributeReadPolicy.applies`][grouped] allows it only when all of these conditions are true:

- The database is Neo4j.
- The request names no metadata.
- Every field that the request names, other than `id` and `__typename`, is an attribute of the kind with a selection inside `GROUPED_ATTRIBUTE_FIELDS`: `id`, `__typename`, `value`, `is_default`, `is_from_profile`, and `is_protected`.

A request that names `display_label` does not meet the last condition, because `display_label` has no selection and is not in the list of attribute names of the schema. The measured request of User Story 1 names `display_label`, so it uses the non-grouped read: 3 attribute rows for each node (`name`, `query`, and the stored `display_label`).

### Python objects that one node produces

The kind `CoreGraphQLQuery` has 9 attributes and 5 relationships. After a `NodeManager.query` read of 1,000 nodes, these objects stay in memory for each node while the caller keeps the result (`full.json`, measured with `gc.get_objects()` and `tracemalloc`):

| Measure, for each node | All attributes | Two attributes named |
|------------------------|----------------|----------------------|
| Objects that the garbage collector tracks | 86.5 | 69.3 |
| Memory blocks | 140.2 | 94.5 |
| Bytes | 17,153 | 12,666 |
| Attributes built | 9 | 9 |
| Relationship managers built | 5 | 5 |

The count of objects that the garbage collector tracks does not include strings, numbers, or dictionaries that contain only such values.

For a kind with A attributes and R relationships, the code builds these objects for each node:

- 1 `Node` and 1 `MetadataInfo` ([`node/__init__.py::Node.__init__`][node]).
- 1 `Timestamp`, because [`node/__init__.py::Node.init`][node] calls `Timestamp(at)` for each node.
- A attribute objects and A `MetadataInfo` objects ([`attribute.py::BaseAttribute.__init__`][attribute]). Each attribute object has 23 instance attributes.
- R `RelationshipManager` objects, R `RelationshipValidatorList` objects with a list and a set each, and R `asyncio.Lock` objects ([`relationship/model.py::RelationshipManager.__init__`][relationship]).
- 1 `DisplayLabel` and 1 `HumanFriendlyIdentifier` when the read returns their stored attributes. Each one has a new `AttributeSchema`, which is a pydantic model, and two lists ([`node/node_property_attribute.py::NodePropertyAttribute.__init__`][label]).

The measured counts for each node match this: 10 `MetadataInfo`, 9 attribute objects, 5 `RelationshipManager`, 5 `RelationshipValidatorList`, 5 `Lock`, 1 `Node`, and 1 `Timestamp`.

The read also builds objects that exist only during the read. For each attribute row of the non-grouped read, the Neo4j driver builds 1 `Record`, 3 relationship objects, and 1.1 to 1.3 node objects with their label sets (`micro.json`, objects that the garbage collector tracks). Infrahub then builds 1 `QueryResult`, 1 `AttributeFromDB`, and 1 list for each row.

Each node is part of reference cycles: every attribute refers to its node in `node`, and the node refers to every attribute. Every relationship manager also refers to its node. Python therefore frees a node only when the garbage collector runs, not when the caller releases the result. A measurement confirms this: with the garbage collector switched off, the 1,000 nodes of a read were still in memory after the caller released the result, and a collection removed them (`gc.json`).

### Every deepcopy on the read path

The read path calls `copy.deepcopy` from one place: the constructor of a pydantic model. The calls were counted with `sys.setprofile` for one read of 1,000 nodes (`micro.json`). The call tree of pyinstrument gives the Infrahub caller (`tree_*.txt`).

| Read | Calls of `deepcopy` in one read of 1,000 nodes | Infrahub caller |
|------|------------------------------------------------|-----------------|
| GraphQL list, two attributes | 1,000 | `DisplayLabel.__init__` |
| GraphQL list with relationships | 1,000 | `DisplayLabel.__init__` |
| `NodeManager.query`, all attributes | 2,000 | `DisplayLabel.__init__` and `HumanFriendlyIdentifier.__init__` |

The chain is: [`node/__init__.py::Node.load`][node] builds a `DisplayLabel` or a `HumanFriendlyIdentifier` for each node. Their constructors call [`schema/basenode_schema.py::BaseNodeSchema.get_attribute`][basenode-schema] with the name `display_label` or `human_friendly_id`. For these two names, `get_attribute` builds a new `AttributeSchema` on every call. The constructor of this pydantic model copies the default values of its private attributes with `deepcopy`.

The copy protects nothing on the read path: the new `AttributeSchema` has the same content for every node of the kind. Its share of the sampled time is 0.4% to 0.5% in the three reads (`full.json`), and the whole `AttributeSchema` constructor takes 1.1% to 1.5%. The baseline profile reported 2.5% for `deepcopy`. This research did not reproduce that share and does not know the reason for the difference.

No other `deepcopy` runs on the read path. The `deepcopy` in [`relationship/model.py::Relationship.resolve`][relationship] runs only when a relationship takes its peer from a resource pool, which is a write.

## Purpose of each step and the callers that need it

| Work for each node or attribute | What it is for | Who needs it |
|---------------------------------|----------------|--------------|
| Node properties `source` and `owner`, and their `_clear_` flags ([`property.py::NodePropertyMixin`][property]) | The provenance and the ownership of a value, and the request to clear them on save | A request that names `source` or `owner`, and every write. The read query returns them only when the request names them ([`graphql/metadata.py::build_metadata_query_options`][metadata]) |
| Flag `is_protected` ([`property.py::FlagPropertyMixin`][property]) | A mark on the value. No permission or constraint check reads it ([database-schema.md][database-schema]) | A request that names `is_protected`, and every write |
| `is_from_profile` and the profile as source | Tells that a profile provides the value | A request that names it. The read does not compute profiles: the query returns the flag ([`query/node.py::NodeListGetAttributeQuery.query_init`][query-node]) |
| Metadata `created_at`, `created_by`, `updated_at`, `updated_by` | Who changed the value and when | A request that names them |
| Validation of the value ([`attribute.py::BaseAttribute.validate`][attribute]) | Rejects a value that does not match the schema | Every write. On a read, it makes the read fail when a stored value is not valid |
| Value presence fields and `from_pool` | Tell whether a mutation payload left a field out, set it to null, or set a value | Writes only |
| Tracking pool | The number pool that tracks a number | A request that names `source` on an attribute that a pool can track, and writes |
| Relationship managers | Keep the relationships of one name and read the peers on first use | Code that reads or changes a relationship |
| `asyncio.Lock` of a relationship manager | Stops two coroutines from reading the peers of the same manager at the same time ([`relationship/model.py::RelationshipManager.get_relationships`][relationship]) | Code that reads the peers of the manager |
| `DisplayLabel` and `HumanFriendlyIdentifier` objects | Return the stored value, or compute it for a node that is not saved ([display-labels-and-hfid.md][labels-doc]) | A request that names `display_label` or `hfid`, and every write |
| Branch of the node ([`node/__init__.py::Node.get_branch_based_on_support_type`][node]) | Chooses the global branch for a kind that does not depend on the branch | Code that writes the node, its attributes, or its relationships. Other callers were not checked |
| Permissions | The list resolver computes them once for each request and passes them to `to_graphql` ([`graphql/resolvers/resolver.py::default_paginated_list_resolver`][resolver]) | A request that names `permissions` |

The flag `is_visible` is not part of the read path. It appears only in two migrations.

### Fields a GraphQL list reads compared with what is built

For the request of User Story 1, the selection is `id`, `display_label`, `name { value }`, and `query { value }`. [`node/__init__.py::Node.to_graphql`][node] and [`attribute.py::BaseAttribute.to_graphql`][attribute] read:

- From the node: `id`, the kind, and the display label.
- From each of the 2 named attributes: `id` and `value`.

What is built for each node (`full.json`, key `retained_objects`):

- 9 attribute objects, each with 23 instance attributes. The 7 attributes that the request does not name receive no data from the query. [`node/__init__.py::Node._process_fields_attributes`][node] builds them with the default value of the schema and `is_default` set to true.
- 5 relationship managers, each with a validator list and a lock. The request names no relationship.
- 1 `DisplayLabel` with a new `AttributeSchema`. To return the display label, [`node/node_property_attribute.py::DisplayLabel.get_value`][label] then builds one more attribute object of class `StringOptional` on each call.

So the response reads 2 values from 2 of the 9 attribute objects, and reads none of the 5 relationship managers.

### Callers of the node read methods

Counted under `backend/infrahub` with `grep -rn "<pattern>" backend/infrahub --include=*.py`:

- `NodeManager.query`: 67 calls in 44 files, with the pattern `NodeManager\.query(\|registry\.manager\.query(\|manager\.query(`.
- `get_many`: 36 calls in 26 files, with the pattern `\.get_many(`.
- `get_one`: 82 calls in 57 files, with the pattern `\.get_one(`.

The GraphQL layer uses the same code for peers: [`graphql/loaders/node.py`][loader-node] calls `NodeManager.get_many`, and the relationship resolvers call `NodeManager.query_peers`, which calls `get_many`. A change in `get_many` and `Node.load` therefore affects every read of the backend, not only list reads.

## Work repeated for each node that depends only on the schema or on the request

Each item below gives the same result for every node of a kind in one request. Each one is verified in the code. The share of the sampled time comes from `full.json` for the read of User Story 1, where it was measured.

- Schema lookup: [`query/utils.py::find_node_schema`][query-utils] looks up the schema for the labels of each node, in order, until one is the schema of a node kind. A label that has no schema raises an exception, which the lookup catches. Share: 1.3%.
- Node class and branch: [`manager.py::identify_node_class`][manager] and `registry.get_branch` run for each node in the loop of `get_many`.
- Valid input names: [`node/__init__.py::Node._process_fields`][node] builds a set from `valid_input_names` for each node. This property of the schema builds new lists on every call ([`schema/basenode_schema.py::BaseNodeSchema.valid_input_names`][basenode-schema]).
- Object template: `_process_fields` awaits `handle_object_template` for each node. It returns immediately when the fields name no object template.
- Generator and processor methods: `_process_fields_attributes` and `_process_fields_relationships` build the names `generate_<field>` and `process_<field>` and look them up on the node for every field of every node. No class under `backend/infrahub` defines a `generate_<field>` method, and `process_label` is the only `process_<field>` method.
- Attribute class: [`node/__init__.py::Node._generate_attribute_default`][node] calls [`types.py::InfrahubDataType.get_infrahub_class`][types] for every attribute of every node. This method calls `importlib.import_module` each time.
- Node properties of an attribute: [`property.py::NodePropertyMixin._init_node_property_mixin`][property] sets 6 instance attributes with `setattr` and names built for each call, then calls the `source` and `owner` setters with `None`. Each setter runs [`property.py::NodePropertyMixin._set_node_property`][property], which builds the type `str | UUID` for an `isinstance` check and sets 2 of the same attributes again. Share: 6.8%, of which more than 4% is in `_set_node_property`.
- Validation limits: [`attribute.py::BaseAttribute.validate_content`][attribute] reads the regular expression, the minimum length, and the maximum length of the schema for every value. Share: about 0.6%.
- Display label and human-friendly ID: the constructors build a new `AttributeSchema` and analyze the template for each node ([`node/node_property_attribute.py::DisplayLabel.analyze_variables`][label]). Share of `DisplayLabel.__init__`: 1.8%.
- Scores of a row: [`query/__init__.py::QueryResult.__init__`][query] reads the relationships of the row three times. Share: 8.0%.
- Position of a label in a row: [`query/__init__.py::QueryResult._get`][query] searches the list of labels twice for each value that the code reads from a row.
- Options of the query: [`query/node.py::NodeListGetAttributeQuery._extract_attribute_data`][query-node] tests 7 metadata options for each row. Each test is an operation on an `enum.Flag`. Share of the `Flag` operations: 1.4%.
- Names of the relationships: [`node/__init__.py::Node.to_graphql`][node] builds the list of the relationship names of the schema for each node.

## Share of the request CPU time that the garbage collector takes

The measurement adds a callback to `gc.callbacks` and sums the CPU time between the start and the end of each collection during one request of 1,000 nodes. It ran on Python 3.13 with the default thresholds, `(2000, 10, 10)`. The backend does not change the settings of the garbage collector: `grep -rn "gc\.\(freeze\|set_threshold\|disable\|collect\)" backend/infrahub --include=*.py` finds nothing.

Median of 7 rounds (`gc.json`):

| Read | CPU time of the request | CPU time in the garbage collector | Share |
|------|-------------------------|-----------------------------------|-------|
| GraphQL list, two attributes | 788 ms | 165 ms | 21% |
| GraphQL list with relationships | 1,670 ms | 703 ms | 42% |
| `NodeManager.query`, all attributes | 2,240 ms | 667 ms | 30% |

A second series splits the time by generation (`gc_generation.json`, 6 rounds). The garbage collector of Python 3.13 has two young generations and one old generation. A collection of the old generation is a full collection.

| Read | Collections of the two young generations in one request | CPU time of these collections | Full collections | CPU time of one full collection |
|------|----------------------------------------------------------|-------------------------------|------------------|----------------------------------|
| GraphQL list, two attributes | 66 to 70, and 6 | 58 ms | 1, in 1 of 6 requests | 701 ms |
| GraphQL list with relationships | 148 to 150, and 13 | 92 ms | 1 in every request | 517 to 638 ms |
| `NodeManager.query`, all attributes | 142 to 145, and 13 | 93 ms | 1 in every request | 457 to 566 ms |

What these measurements show:

- Most of the time is in full collections. The collections of the young generations take 4% to 7% of the CPU time of a request.
- The reads with relationships and with all attributes trigger one full collection in every request. The read with two attributes triggers one in some requests.
- The time of a full collection depends on the objects of the whole process, not only on the request. The test process had 742,511 tracked objects before the requests. With `gc.freeze()` called before the request, which excludes the objects that exist at that time from later collections, a full collection inside the request took 95 to 147 ms.
- A collection of the youngest generation starts each time the process has 2,000 more tracked objects. 68 collections in one request mean about 136,000 more tracked objects, or about 136 for each node, for the read with two attributes. For the read of all attributes, 143 collections mean about 286 for each node.
- In the list with relationships, the full collection inside the request collected about 132,000 objects. These are objects in reference cycles that the request had already released.

Three settings were compared in the same rounds (`gc.json`, median CPU time of the request):

| Setting | GraphQL list, two attributes | GraphQL list with relationships | `NodeManager.query`, all attributes |
|---------|------------------------------|---------------------------------|--------------------------------------|
| Default | 788 ms | 1,670 ms | 2,240 ms |
| `gc.freeze()` before the request | 660 ms | 1,190 ms | 1,748 ms |
| First threshold raised from 2,000 to 100,000 | 625 ms | 1,069 ms | 1,577 ms |

With the garbage collector switched off for the time of the request, the CPU time was 37% lower for the list with two attributes and 47% lower for the list with relationships (`whole.json`, median of 7 rounds). For `NodeManager.query` the result was within the variation.

What is not known:

- The share on Python 3.14. The container image uses Python 3.14, and this research ran no measurement on it.
- The number of tracked objects in an API server process, on which the time of a full collection depends.
- How often a full collection runs for requests of fewer nodes, such as a page of 50 nodes.
- The effect of `gc.freeze()` or of a higher threshold on the memory of the process.

## Measured effect of each tested change on a whole request

Each row is a test version of one change, applied with `monkeypatch` for the time of the measurement. The figures are the Python CPU time of one whole request for 1,000 nodes: median of 7 rounds, then the lowest value, then the change against the version before the change (`whole.json`). Every response of the GraphQL request with two attributes was identical to the response before the change.

| Test version | GraphQL list, two attributes | `NodeManager.query`, all attributes |
|--------------|------------------------------|--------------------------------------|
| Before the change | 972 ms, lowest 926 ms | 1,823 ms, lowest 1,722 ms |
| Build only the attributes that the read returns, and no relationship manager | 550 ms, lowest 502 ms: 43% lower | Within the variation |
| Use the grouped read when the request names `display_label` | 459 ms, lowest 356 ms: 53% lower | Does not apply |
| Set the node properties without `setattr`, and score each row in one pass | 927 ms, lowest 804 ms: within the variation | Within the variation |
| The first three versions together | 280 ms, lowest 251 ms: 71% lower | Within the variation |

Other results:

- For the GraphQL list with relationships, only the version that sets the node properties without `setattr` and scores each row in one pass was measured: 1,599 ms against 1,849 ms, within the variation. The other test versions do not support a request that names relationships, so their effect on this request is not known.
- For `NodeManager.query` with two attributes named, the version that builds only the attributes that the read returns lowered the CPU time by 41%, from a median of 1,031 ms to 606 ms, in 6 rounds (`full.json`).
- A request that does not name `display_label` already uses the grouped read. Its CPU time was 360 ms, against 1,188 ms for the same request with `display_label`, in the same 6 rounds (`full.json`).
- Without the validation of the values that are read from the database, the CPU time did not change beyond the variation, for the whole request and for the step alone.
- For each step alone (`micro.json`, lowest of 7 runs, read with two attributes): the build of 1,000 nodes went from 139 ms to 121 ms without `setattr` in the node properties, to 65 ms with only the attributes that the read returns and no relationship manager, and to 52 ms with both and no validation. The wrap of 3,000 rows went from 53 ms to 19 ms when each row is scored in one pass.
- Response dictionaries that are built directly from the `AttributeFromDB` objects, with code written by hand for the fields of this request, took 2.3 ms for 1,000 nodes, against 152 ms for the build of the nodes and `to_graphql` together. This code handles none of the cases that `to_graphql` handles, so 2.3 ms is a lower limit and not an estimate.

The gain of the whole request is larger than the gain of the step alone. For the version that builds only the attributes that the read returns, the step alone gains 74 ms and the whole request gains about 420 ms. The measurements of the garbage collector suggest the cause: fewer objects trigger fewer collections. The time in the garbage collector was not measured for the test versions, so this link is not verified.

## Behavior that a rewrite must preserve

### Public attributes and methods of a node

Code under `backend/infrahub` and the tests read these members of [`node/__init__.py::Node`][node]:

- Each attribute and each relationship manager as an instance attribute with the name of the field, for example `node.name.value` and `node.tags`. The typed protocols in `backend/infrahub/core/protocols.py` declare these names.
- `id`, `db_id`, `get_id`, `get_kind`, `get_schema`, `get_branch`, `get_labels`, `get_branch_based_on_support_type`.
- `get_attribute`, `get_relationship`, `get_relationship_by_identifier`, `get_relationships`, `mark_relationships_as_fetched`. `get_attribute` and `get_relationship` raise `ValueError` when the name is not a field of the kind.
- `_attributes` and `_relationships`: the lists of the field names. `save`, `delete`, `resolve_relationships`, `validate_relationships`, and `mark_relationships_as_fetched` iterate over them. `from_graphql` and `read_peers_not_in_hand` test whether a name is in them.
- `get_display_label`, `get_hfid`, `get_hfid_as_string`, `get_materialized_hfid`, `has_display_label`, `has_human_friendly_id`, `display_label_needs_read`, `hfid_needs_read`, `compute_labels`, `get_path_value`.
- `uses_profiles`, which reads `is_from_profile` on every attribute.
- `init`, `new`, `new_from_fields`, `load`, `save`, `delete`, `from_graphql`, `to_graphql`, `resolve_relationships`, `read_peers_not_in_hand`.
- The metadata methods `_get_created_at`, `_get_created_by`, `_get_updated_at`, `_get_updated_by`, and their setters.
- Node classes of 7 kinds, registered in [`initialization.py::initialize_registry`][initialization]: `BuiltinIPPrefix`, `CoreIPAddressPool`, `CoreIPPrefixPool`, `CoreNumberPool`, `CoreGlobalPermission`, `CoreObjectPermission`, and `CoreProposedChange`. `BuiltinIPPrefix`, the two permission classes, and `CoreProposedChange` extend `to_graphql`. [`manager.py::identify_node_class`][manager] chooses the class from the kind or from a generic that the kind inherits from.

Behavior of a read that names only some fields:

- The node has every attribute of the kind. An attribute that the read did not name has the default value of the schema and `is_default` set to true.
- The node has every relationship manager of the kind. A manager whose relationship the read did not name reads its peers from the database on first use. A synchronous read before that raises `LookupError`. The test `test_get_many_attribute_fields_leave_relationships_to_be_read_on_demand` in `backend/tests/component/core/test_manager_node.py` checks this.
- A read fails with `SchemaNotFoundError` when a node has no schema on the branch ([`manager.py::NodeManager.get_many`][manager]).
- A read fails with `ValidationError` when a stored value does not pass [`attribute.py::BaseAttribute.validate`][attribute], because the constructor of an attribute validates every value that is not null and [`node/__init__.py::Node._process_fields`][node] raises the collected errors. Whether a test covers this case is not known.

### Public attributes and methods of an attribute and of the property mixins

Members of [`attribute.py::BaseAttribute`][attribute] that other code reads:

- `id`, `db_id`, `name`, `node`, `schema`, `branch`, `at`, `value`, `is_default`, `is_from_profile`, `from_pool`, `tracking_pool`, `tracking_pool_known`, `value_presence`, `from_pool_presence`, `is_default_presence`.
- `get_kind`, `get_value`, `get_property`, `set_default_value`, `validate`, `to_db`, `load_from_db`, `save`, `delete`, `to_graphql`, `from_graphql`, `get_create_data`, `get_db_node_type`, `get_branch_based_on_support_type`.
- The derived properties of the subclasses, for example `obj`, `prefixlen`, and `netmask` on `IPNetwork`, and `label`, `color`, and `description` on `Dropdown`.

Members of [`property.py::FlagPropertyMixin`][property] and [`property.py::NodePropertyMixin`][property], which `BaseAttribute` and `Relationship` share:

- `is_protected`, with the class default `False`.
- `source_id` and `owner_id`.
- `source` and `owner`. Each one raises `LookupError` when the node is not loaded.
- `get_source`, `get_owner`, `set_source`, `set_owner`, `clear_source`, `clear_owner`, `is_clear`.
- The class lists `_flag_properties` and `_node_properties`, which [`attribute.py`][attribute], [`relationship/model.py`][relationship], [`types.py`][types], and `backend/infrahub/core/query/relationship.py` read.

Members of [`relationship/model.py::RelationshipManager`][relationship] that the read path uses: `schema`, `name`, `node`, `branch`, `at`, `has_fetched_relationships`, `lock`, `get_one`, iteration, `get_peer`, `get_peers`, `get_relationships`, `update`.

### Tests that cover the read path

These files contain the tests that run the read path directly. Count the tests of a file with `grep -c "def test_" <file>`.

- `backend/tests/component/core/test_manager_node.py`: `get_one`, `get_many`, `query`, reads that name fields, node classes, reads across branches.
- `backend/tests/component/core/test_node.py`, `test_attribute.py`, `test_relationship.py`, `test_relationship_manager.py`, and `backend/tests/unit/core/test_attribute.py`: the node, attribute, and relationship classes.
- `backend/tests/component/core/test_node_query.py`, `test_node_get_list_query.py`, `test_query.py`, and `backend/tests/unit/core/test_query.py`: the queries and `QueryResult`.
- `backend/tests/unit/core/test_grouped_attribute_read.py`: the conditions of the grouped read.
- `backend/tests/component/core/test_node_manager_prefetch_metadata.py` and `test_node_stored_labels_query.py`: metadata and stored labels.
- `backend/tests/component/graphql/`: the GraphQL queries and mutations, which use the read path through the resolvers.
- `backend/tests/benchmark/test_graphql_query.py`, `test_nodemanager_filtered_lookups.py`, and `test_nodemanager_peers.py`: the benchmarks. `test_graphql_query.py` loads 250 nodes.

No test measures the CPU time or the number of objects of a list read of 1,000 nodes.

## Options compared

| Option | Expected gain in Python CPU time | Risk | Effort | Needs a decision |
|--------|----------------------------------|------|--------|------------------|
| 1. Build only what the request names | 43% lower for the GraphQL list with two attributes (measured in a test version). Not known for the list with relationships. No gain shown for a read of all attributes | Medium: code that reads a field that the read did not name | Medium | Yes: the value of a field that the read did not name |
| 2. Use the grouped read when the request names `display_label` | 53% lower for the GraphQL list with two attributes (measured in a test version, identical response) | Low to medium: the rules of the display label and of the human-friendly ID | Small | No |
| 3. Do the work that depends only on the schema once | Within the variation for a whole request. 13% lower for the build step and 64% lower for the wrap of the rows, each step alone | Low | Small | No |
| 4. Read-only form of a node for GraphQL list reads | Not measured for a whole request. Lower limit of the step: 2.3 ms against 152 ms for 1,000 nodes | High: a second implementation of the rules of `to_graphql` | Large | Yes |
| 5. Rust extension through PyO3 for the conversion of rows to nodes | Not measured | High: build, release, and two languages | Large | Yes: a new build toolchain |
| 6. Settings of the garbage collector for the API server | 16% to 36% lower in the test process, for the three reads (measured). Not known in an API server | Medium: a setting for the whole process, and an unknown effect on memory | Small | Yes |

### Option 1: build only what the request names

The node builds an attribute or a relationship manager when the read returns data for it, or when code first reads it. The node keeps the lists `_attributes` and `_relationships` complete.

- Gain: 43% lower CPU time for the GraphQL list with two attributes, and 41% lower for `NodeManager.query` with two attributes named. A read of all attributes gains only the relationship managers, and the measurement shows no gain beyond the variation.
- Risk: every member in [Behavior that a rewrite must preserve](#behavior-that-a-rewrite-must-preserve) must still work for a field that is built on first use. `save`, `delete`, and `uses_profiles` read every attribute. `hasattr` and `getattr` with a default on a node must give the same result as before.
- Effort: medium. The change is in `Node` and affects every read of the backend.
- The test version did not build the fields on first use: it left them out. Its response was identical for the measured request. The cost of building a field on first use is not measured.

### Option 2: use the grouped read when the request names the display label

The conditions of the grouped read accept a request that names `display_label`, and the read returns the stored display label with the other values.

- Gain: 53% lower CPU time for the GraphQL list with two attributes, with an identical response. The number of attribute rows decreases from 3 rows for each node to 1 row for each node, and the rows contain values instead of whole vertices and edges.
- Risk: the display label has rules for an empty stored value and for a kind with no display label ([display-labels-and-hfid.md][labels-doc]). The test version was checked on one kind and one request. The human-friendly ID is a list attribute and was not tested. The grouped read does not apply when the request names metadata, or on a database other than Neo4j.
- Effort: small. The grouped read and its fallback exist.
- This option changes the rows that the Neo4j driver decodes, so part of its gain is in the driver and not in the build of the nodes.

### Option 3: do the work that depends only on the schema once

The list in [Work repeated for each node that depends only on the schema or on the request](#work-repeated-for-each-node-that-depends-only-on-the-schema-or-on-the-request) is the scope. Two items were measured in a test version:

- Node properties set without `setattr` and without the union type: the build of 1,000 nodes went from 139 ms to 121 ms, 13% lower.
- Rows scored in one pass: the wrap of 3,000 rows went from 53 ms to 19 ms, 64% lower.

For a whole request, the two together are within the variation: a median 5% lower for the GraphQL list with two attributes. The other items of the list are not measured. One `AttributeSchema` for each kind instead of one for each node would remove every `deepcopy` of the read path.

- Risk: low. Each item keeps the same result.
- Effort: small for each item.

### Option 4: read-only form of a node for GraphQL list reads

The list resolver builds the response dictionaries from the rows of the query, without `Node` objects.

- Gain: not measured for a whole request. For the step alone, code written by hand for one request took 2.3 ms against 152 ms. A complete version must apply the rules below, so its time is higher and not known.
- Risk: high. [`node/__init__.py::Node.to_graphql`][node] and [`attribute.py::BaseAttribute.to_graphql`][attribute] contain rules that a second implementation must repeat and keep equal: the conversion of the value for each attribute kind, enumerations, the hiding of sensitive values, permissions, the profile as source, the tracking pool as source, the display label, and the metadata. The node classes of 4 kinds extend `to_graphql`. Backend code that receives nodes from `NodeManager.query` could not use this form.
- Effort: large.
- Options 1 and 2 remove most of the same cost with the existing classes. Measure again after them before a decision on this option.

### Option 5: Rust extension through PyO3

A Rust function converts the rows to nodes.

- Gain: not measured. Three facts limit it:
  - The steps of this research take 274 ms of the 932 ms of Python CPU time of the baseline request, each step alone. A Rust version cannot save more than these steps cost, plus the garbage collector time that they cause.
  - Callers receive Python objects: `Node`, the attribute classes, and the relationship managers, with the members listed above. A Rust function that builds the same Python objects allocates the same number of objects with the same reference cycles. The measurements indicate that the number of objects costs more than the conversion itself.
  - The gain therefore depends on fewer objects, which is Option 1 or Option 4. Both are possible in Python.
- Risk: high. The repository has no Rust file and no `Cargo.toml` (`git ls-files`). The build backend is `hatchling` ([`pyproject.toml`][pyproject]). One dependency, `neo4j-rust-ext`, is built from Rust and is installed as a built package, with no Rust toolchain on the machine. An extension that is built from source in this repository would need a Rust toolchain in every place where the backend package is built. This research did not list these places.
- Effort: large.
- A new dependency needs the user's approval ([`AGENTS.md`][agents], "Ask First"). This research records the decision as open.

### Option 6: settings of the garbage collector for the API server

The API server calls `gc.freeze()` after it has loaded the schema, or raises the first threshold. This option is outside the build of nodes. It is listed because the measurements show that the garbage collector takes 21% to 42% of the CPU time of the three reads.

- Gain: in the test process, `gc.freeze()` lowered the median CPU time of the three reads by 16%, 29%, and 22%, and a first threshold of 100,000 lowered it by 21%, 36%, and 30% (`gc.json`).
- Risk: medium. The setting applies to the whole process and to every request. A higher threshold keeps released objects in memory for longer. The effect on memory was not measured. The effect on Python 3.14 is not known.
- Effort: small.
- Options 1 and 2 lower the number of objects for each node, so they lower the same cost in a different way. This option and Options 1 and 2 can be used together.

## Recommendation

Do Options 2, 1, and 3, in this order. All three stay in Python, keep the existing classes, and need no new dependency.

1. Option 2 first: it is the smallest change and has the largest measured gain for the request of User Story 1.
2. Option 1 second: it applies to every read that names fields, on any database, and with metadata.
3. Option 3 third: its measured gain for a whole request is small, and each item is independent.

Expected gain: the three together lowered the Python CPU time of the GraphQL list with two attributes by 71% in a test version, from a median of 972 ms to 280 ms, with an identical response. The median wall time went from 1,453 ms to 722 ms on the loaded machine. The gain for the list with relationships and for a read of all attributes is not known: no test version covers the first, and the second showed no gain beyond the variation. Part of the gain comes from fewer collections of the garbage collector in the test process, so the gain in an API server and on Python 3.14 can differ.

Before the plan is written:

- Repeat the measurements on Python 3.14 and on a machine with no other load. The largest gains in this research depend on how often the garbage collector runs, and its behavior on Python 3.14 was not measured.
- Count the tracked objects of a running API server, because the time of a full collection depends on them.
- Measure a kind with more attributes and relationships than `CoreGraphQLQuery`.

Do not start Option 4 or Option 5 before these three changes are measured again. Both cost more, and the cost that they would remove is the cost that Options 1 and 2 already lower.

## Open decisions

- Rust extension and build toolchain (Option 5): whether to add them. A new dependency needs the user's approval ([`AGENTS.md`][agents], "Ask First"). This research recommends not to add them as a first step.
- Field that the read did not name: what a node returns when code reads an attribute that the read did not name. Before the change it returns the default value of the schema with `is_default` set to true, which can differ from the stored value. The choices are to keep this, to read the stored value when code first reads the attribute, or to raise an error. Which callers depend on the present behavior is not known.
- Stored value that is not valid: whether a read must still fail with `ValidationError`. The specification keeps this behavior. The measurement shows no gain from removing the validation, so this research sees no reason to change it.
- Settings of the garbage collector for the API server (Option 6): whether to call `gc.freeze()` after the schema is loaded, or to raise the thresholds. This is a setting for the whole process and is outside the build of nodes, so it needs its own measurement on Python 3.14, with the memory of the process.
- Read-only form of a node (Option 4): whether to build it after Options 1 to 3 are measured again.
- Benchmark for 1,000 nodes: whether it runs in CI on every pull request or only with the label for intensive benchmarks. A change to a CI workflow needs the user's approval ([`AGENTS.md`][agents], "Ask First").
- Thresholds of the success criteria: the thresholds in the specification come from a loaded machine and from Python 3.13. They must be confirmed.

## Sources

- Baseline results: [profile.json](../draft-read-path-baseline/profile.json)
- Baseline harness: [README.md of the baseline](../draft-read-path-baseline/README.md)
- Results of this research: [measurements/](measurements/README.md)
- [Backend architecture][architecture], [query pattern][query-pattern], [database schema][database-schema], and [display labels and human-friendly IDs][labels-doc]
- Code: the links in the text

[agents]: ../../../AGENTS.md
[architecture]: ../../knowledge/backend/architecture.md
[attribute]: ../../../backend/infrahub/core/attribute.py
[basenode-schema]: ../../../backend/infrahub/core/schema/basenode_schema.py
[database-schema]: ../../knowledge/backend/database-schema.md
[dockerfile]: ../../../development/Dockerfile
[grouped]: ../../../backend/infrahub/core/grouped_attribute_read.py
[initialization]: ../../../backend/infrahub/core/initialization.py
[label]: ../../../backend/infrahub/core/node/node_property_attribute.py
[labels-doc]: ../../knowledge/backend/display-labels-and-hfid.md
[loader-node]: ../../../backend/infrahub/graphql/loaders/node.py
[manager]: ../../../backend/infrahub/core/manager.py
[metadata]: ../../../backend/infrahub/graphql/metadata.py
[node]: ../../../backend/infrahub/core/node/__init__.py
[property]: ../../../backend/infrahub/core/property.py
[pyproject]: ../../../pyproject.toml
[query]: ../../../backend/infrahub/core/query/__init__.py
[query-node]: ../../../backend/infrahub/core/query/node.py
[query-pattern]: ../../knowledge/backend/query-pattern.md
[query-utils]: ../../../backend/infrahub/core/query/utils.py
[relationship]: ../../../backend/infrahub/core/relationship/model.py
[resolver]: ../../../backend/infrahub/graphql/resolvers/resolver.py
[types]: ../../../backend/infrahub/types.py
