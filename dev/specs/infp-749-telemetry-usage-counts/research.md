# Research: Usage counts in the daily telemetry report

**Date**: 2026-11-26 | **Plan**: [plan.md](plan.md) | **Spec**: [spec.md](spec.md)

Each entry gives the decision, the reason and the alternatives that were rejected. Entries R1 to R15 come from the design doc and from checks that were run on 2026-11-26 with Prefect 3.8.6 and a test Neo4j. Each entry says whether a fact was run or only read in the code. R8 and R16 contain proposals that the design doc does not decide; they are labelled.

The Technical Context of the plan has no open clarification.

## R1. The run figures come from the task manager's run history, one call per workflow

- **Decision**: read `POST /flow_runs/history` once per named workflow, with `flows.name.any_` set to the workflow name and one interval that covers the whole day (`history_interval_seconds` equal to the length of the window).
- **Rationale**: the route returns, per state, the number of runs (`count_runs`) and the summed run time (`sum_estimated_run_time`). The route groups by state and never by flow, so one response cannot be split by workflow. A workflow with no run and a workflow name that the task manager does not know both return an empty list of states with HTTP status 200.
- **Checked**: run on Prefect 3.8.6 with SQLite and with PostgreSQL 18.6.
- **Alternatives considered**:
  - One call without a flow filter: the response has no flow name, so the rows cannot be made.
  - Reading the runs 200 at a time and counting them in Infrahub: more calls, and more data read than needed.
  - One named field per figure, the way webhook deliveries are counted: each new question needs a new field and a release.

## R2. Rows are added up by state type, and seconds are rounded after the sum

- **Decision**: add up the entries of one state type into one row, then round the summed run time to whole seconds. The pure function `task_manager.py::build_workflow_run_rows` does this and makes no call.
- **Rationale**: the task manager returns one entry per state name, so one state type can come back in several entries. Seeded runs returned `FAILED/Failed` and `FAILED/TimedOut` as two entries. `sum_estimated_run_time` is a decimal number: PostgreSQL returned `3.519877` for runs that SQLite reported as `3.0`. Rounding each entry first would lose up to half a second per entry.
- **Checked**: run on Prefect 3.8.6.
- **Alternatives considered**: one row per state name. The state names are Prefect's own detail and would change the row key that the data warehouse reads.

## R3. Only the four end states are reported

- **Decision**: report rows for `COMPLETED`, `FAILED`, `CRASHED` and `CANCELLED`, in that order, and leave out every other state type.
- **Rationale**: the response also contains states that are not end states, for example `RUNNING`. For a run that has not ended, the run time is the time up to the moment of the report, so `run_seconds` would mean a different thing per state.
- **Consequence**: a run that has not ended when the report runs is never counted, in that report or a later one.

## R4. A run belongs to the day it was expected to start

- **Decision**: pass the window of `utils.py::get_activity_window` as `history_start` and `history_end`.
- **Rationale**: the run history assigns a run to an interval by its expected start time, and the interval includes its start and excludes its end. This was read in the Prefect 3.8.6 source (`server/api/run_history.py`) and confirmed by the component test, which seeds runs at the first instant of the day, at the first instant of the next day and one minute before the day.
- **Consequence**: the existing webhook counts (`task_manager.py::count_webhook_runs`) use the start time of a run, and events use the time they occurred. A figure that combines run rows with event counts can be off by a few for one day.

## R5. The 8 workflow names come from the workflow catalogue

- **Decision**: build the list `task_manager.py::REPORTED_WORKFLOW_NAMES` from the catalogue definitions `REQUEST_GENERATOR_RUN`, `RUN_GENERATOR_AS_CHECK`, `REQUEST_ARTIFACT_GENERATE`, `GIT_REPOSITORIES_CHECK_ARTIFACT_CREATE`, `GIT_REPOSITORY_USER_CHECK_RUN`, `TRANSFORM_PYTHON_RENDER`, `TRANSFORM_JINJA2_RENDER` and `REQUEST_PROPOSED_CHANGE_PIPELINE`. The component test pins the 8 names as literal strings.
- **Rationale**: the workflow name in the catalogue equals the flow name in the task manager; an existing unit test requires it (`backend/tests/unit/workflows/test_catalogue.py`). The data warehouse reads the rows by name, so a renamed workflow must fail a test.
- **What one run means** (read in the code, then run on a deployment, see "Run on a deployment" below):
  - `git-repository-run-user-check` is one check definition for one target. The workflow before it starts one `CoreUserValidator` per check definition, then runs the check once per member of the definition's target group, or once when the definition has no target group (`git/tasks.py::trigger_repository_user_checks_definitions`).
  - `generator-run` and `run-generator-as-check` are each one generator definition for one target. Neither starts the other.
  - `artifact-generate` and `git-repository-check-artifact-create` are each one artifact generation. Neither starts the other.
  - `proposed-changed-pipeline` starts the next workflows with `submit_workflow` and does not wait for them (`proposed_change/tasks.py::run_proposed_change_pipeline`).
  - Only the REST endpoints `/api/transform/python/{transform_id}` and `/api/transform/jinja2/{transform_id}` start the two transformation workflows.
- **Which state a run ends in when the work fails** (read in the code; a short script on Prefect 3.8.6 confirmed that a flow that returns a failure conclusion ends in `COMPLETED` and that a flow that raises ends in `FAILED`; then run on a deployment, see "Run on a deployment" below):
  - `generator-run` (`generators/tasks.py::run_generator`) and `artifact-generate` (`git/tasks.py::generate_artifact`) raise the exception again, so the run ends in `FAILED`. The two transformation workflows do not catch exceptions.
  - `git-repository-check-artifact-create` (`artifacts/tasks.py::create`) catches every exception of the render, saves a check with the conclusion `failure` and returns, so the run ends in `COMPLETED`.
  - `run-generator-as-check` (`proposed_change/tasks.py::run_generator_as_check`) catches the exception, sets the conclusion to `failure` and returns, so the run ends in `COMPLETED`.
  - `git-repository-run-user-check` (`git/tasks.py::run_user_check`) catches `CheckError`, saves the check with the conclusion `failure` and returns, so the run ends in `COMPLETED`.
- **Run on a deployment** (2026-11-29, task T037): a local deployment built from the branch, with two task workers. Its repository was the test repository `backend/tests/fixtures/repos/car-dealership` with three additions that raise an exception: a generator, a Python transformation with an artifact definition, and a Jinja2 template. The target group had four people. Two proposed changes were opened. `task_manager.py::gather_workflow_runs` returned these rows for the UTC day:

  | Workflow | End state | Runs | Run seconds | What ran |
  |----------|-----------|------|-------------|----------|
  | `generator-run` | `COMPLETED` | 16 | 54 | 4 generator definitions for 4 targets |
  | `generator-run` | `FAILED` | 4 | 11 | The generator that raises, for 4 targets |
  | `run-generator-as-check` | `COMPLETED` | 4 | 15 | 4 generator definitions for the one target that the second proposed change affects. One of the 4 is the generator that raises |
  | `artifact-generate` | `COMPLETED` | 20 | 50 | 5 artifact definitions for 4 targets |
  | `artifact-generate` | `FAILED` | 4 | 7 | The artifact definition whose transformation raises, for 4 targets |
  | `git-repository-check-artifact-create` | `COMPLETED` | 6 | 10 | 6 artifact definitions for the one affected target. One of the 6 generations failed |
  | `git-repository-run-user-check` | `COMPLETED` | 10 | 9 | In each proposed change, one check with no target group and one check for 4 targets. 3 of the 5 checks failed in each proposed change |
  | `transform_render_python` | `COMPLETED` | 1 | 0 | One call of the REST endpoint |
  | `transform_render_python` | `FAILED` | 1 | 0 | One call for the transformation that raises. The endpoint answered with status 500 |
  | `transform_render_jinja2_template` | `COMPLETED` | 1 | 2 | One call of the REST endpoint |
  | `transform_render_jinja2_template` | `FAILED` | 1 | 0 | One call for the template that raises. The endpoint answered with status 500 |
  | `proposed-changed-pipeline` | `COMPLETED` | 2 | 8 | 2 proposed changes |

  What the run showed:
  - The end states are the ones listed above. Outside a proposed change, failed work ends in `FAILED`. Inside a proposed change, the generator that raises and the artifact generation that raises ended in `COMPLETED`; Infrahub saved a `CoreGeneratorCheck` and a `CoreArtifactCheck` with the conclusion `failure`, and the two validators ended with the conclusion `failure`.
  - A check whose code raises an exception also ends in `COMPLETED`. The check for a person with no age raised a `TypeError`; `git/integrator.py` turns it into a `CheckError`, and the check was saved with the conclusion `failure`.
  - One run is one definition for one target, as read in the code. Of the 5 generator definitions, the one with `execute_in_proposed_change: false` did not run inside the proposed change.
  - Inside a proposed change, `run-generator-as-check` and `git-repository-check-artifact-create` ran only for the targets that the change affects. Every generator definition and every artifact definition had run for every target on the default branch before; a target with no generator instance or no artifact also gets a run (see "Found with the test" below). The first proposed change changed the description of a person, which no generator query and no artifact query reads. Its pipeline started no run of the two workflows, and its generator validators and artifact validators ended with the conclusion `success`. The second proposed change changed an age and the name of a car, which the queries read. `git-repository-run-user-check` ran for every target in both proposed changes.
- **The stored report of that day** (read on 2026-11-30, task T037): the daily workflow was started by hand after the UTC day had ended. The report was stored with the send status `sent`, and the local copy of the receiving service (R13) answered with status 200.
  - `activity_24h.workflow_runs` held 12 rows, the same rows that `task_manager.py::gather_workflow_runs` returned for the day: the rows of the table above, with 3 runs and 12 seconds for `proposed-changed-pipeline` after the third proposed change of R17.
  - `activity_24h.validators_started` held 18 for `CoreArtifactValidator`, 12 for `CoreGeneratorValidator`, 3 for `CoreRepositoryValidator` and 6 for `CoreUserValidator`. For each of the three proposed changes that is 6 artifact definitions, the 4 generator definitions that run inside a proposed change, 1 repository and 2 check definitions. The event log of the deployment held the same number of `infrahub.validator.started` events for each kind, 39 in total, which is the value of `checks_started`.
  - `CoreDataValidator` and `CoreSchemaValidator` were `0`, although each of the three proposed changes had one validator of each kind with a start time. R7 gives the cause.
  - The first proposed change, which affected no target, still started its 6 artifact validators and its 4 generator validators. A started validator is therefore not a run of the workflow.
  - `checks_passed` was 28 and `checks_failed` was 10, the numbers of passed and failed events. One artifact validator of the third proposed change never ended, because its workflow was cancelled during the test.
  - `artifacts_created` was 20 and `artifacts_updated` was 4: 2 update events on the branch of the second proposed change and 2 on the deleted branch of the third. The formula of the contract gives 20 + 6 − 20 − 4 = 2 artifact generations that left the content unchanged or failed inside a proposed change. The second proposed change alone had 4: of its 6 runs, 2 updated an artifact, 1 failed and 3 left the content unchanged. The difference is the 2 update events of the deleted branch, whose 5 runs were in no row at the time of the test (R17).
- **Found with the test** (2026-11-30, task T057): inside a proposed change a generator also runs for every target that has no generator instance of the definition yet, and an artifact is generated for every target that has no artifact of the definition yet (`core/regeneration/members.py::run_generator` and `should_render_artifact`). The first run of the test had started 2 of the 4 generator definitions on the default branch. The proposed change affects 1 of the 2 people, and it started 6 runs of `run-generator-as-check`, not 4: 1 run for each of the 2 definitions that had run before, and 2 runs for each of the 2 that had not. The contract and the knowledge doc said "only for the targets that the change affects"; both are corrected.
- **Consequence**: for the three workflows that run inside a proposed change, the rows do not separate failed work from successful work. A failed artifact generation sends no created or updated event, so the number of unchanged artifact generations that the reader computes also contains the artifact generations that failed inside a proposed change. The design doc states in its behaviour rows that a failed artifact generation appears in a failed row for both workflows; this entry corrects that for `git-repository-check-artifact-create`.
- **Alternatives considered**:
  - Rows for every workflow of the catalogue: 93 workflows in Community, 93 calls a day and a largest request body of about 41 KB.
  - Four grouped rows, one per figure: the reader loses the split inside a group, and the grouping is fixed in Infrahub's code.

## R6. A failed read gives one row with null figures, and every read is always made

- **Decision**: run the read of each workflow through `utils.py::safe_metric`. When it returns `None`, add one row with the workflow name and `state`, `runs` and `run_seconds` set to `None`. Make the read for all 8 workflows whatever the number of failures.
- **Rationale**: the reader keeps the rows of the reads that worked and can tell which workflow could not be read. This is the one exception to the rule that a failed source is one `null` value.
- **Consequence**: a read that gets no answer takes about 7 minutes: 6 attempts of 60 seconds and 62 seconds of waits between them (`request_timeout` of 60 seconds, `max_retries` of 5, and waits of 2, 4, 8, 16 and 32 seconds in the Prefect 3.8.6 client). These are Prefect's defaults; Infrahub sets no shorter limit. Without a deadline, the 8 run history reads and the 6 validator counts could delay the report by about 100 minutes. The times are computed from the settings and were not measured. When the task manager answers no call at all, the report is not stored, as before the change: `tasks.py::AnonymousTelemetryGatherer.gather` reads the work pools, the event totals and the automations with no protection.
- **Decided by the owner on 2026-11-27**: each of the 14 new reads has a deadline of 60 seconds (R18). A shorter timeout of the client was not chosen: it is not a limit on the number of failed reads, and it does not remove the waits between the attempts, 62 seconds for each unanswered read.
- **Alternatives considered**:
  - `null` for the whole list when one call fails: one failed call discards the results of the others.
  - Stopping after 3 failed calls in a row: rejected by the owner of the telemetry code.
  - A first call that finds which workflows had a run, then one call for each of those only: rejected by the owner of the telemetry code, who chose to always make every call.

## R7. Started validators are counted per kind with a label filter on the event's own resource

- **Decision**: reuse `task_manager.py::count_windowed_event` and add an optional `resource_labels` filter. Count the `ValidatorStartedEvent` once per validator kind with `{"infrahub.node.kind": [kind]}`.
- **Rationale**: `POST /events/count-by/event` accepts `filter.resource.labels` beside the event name and the time window. The label is set on the event's own resource (`events/validator_action.py`). A filter on `any_resource.labels` also matches related resources, so it would count an event under the kind of a node it only relates to.
- **Checked**: run on Prefect 3.8.6. The filter returned 3 for 3 seeded events, 2 for a second kind and an empty list for a kind with no event.
- **Consequence**: one call to the task manager per validator kind each day.
- **Two kinds send no started event** (found on 2026-11-30 in the stored report of the deployment of task T037, R5, then read in the code):
  - Infrahub sends the started event in `validators/tasks.py::start_validator`. The artifact, generator, repository and user validators are created there.
  - The data integrity validator (`CoreDataValidator`) and the schema integrity validator (`CoreSchemaValidator`) are created by `core/integrity/object_conflict/conflict_recorder.py::ObjectConflictValidatorRecorder`, which sends no event. The event log of the deployment held no started, passed or failed event for the two kinds.
  - So the keys `CoreDataValidator` and `CoreSchemaValidator` are `0` in every report, and `checks_started`, `checks_passed` and `checks_failed` do not count the two kinds either. This was so for the three older counts before the change.
  - The pipeline starts the data integrity check when the branch changes a node, and the schema integrity check when the branch changes a node or the schema (`proposed_change/tasks.py::run_proposed_change_pipeline`). The report has no count of either.
  - **Decision in this change**: keep the two keys. On 2026-12-01 the reviewer of the pull request stated that sending the started event for the two kinds is not part of this change, and that the two keys are `0` until Infrahub sends it. The contract and the knowledge doc state the limit.
  - **Options that were open before that decision** [CLAUDE RECOMMENDED – based on the facts above]:
    - Keep the two keys and state that they are `0`. A later Infrahub release that sends the event for the two kinds is then counted with no change to telemetry. This is what the change does now.
    - Leave the two kinds out of the map. This needs a fixed list of kinds in the code, which R8 avoided.
    - Send the started event for the two kinds. This changes the events that Infrahub sends and the value of `checks_started`, and is not a telemetry-only change.

## R8. The validator kinds are read from the schema of the default branch

- **Decision**: the kinds are the `used_by` list of the generic `CoreValidator` in the schema of the default branch, sorted (`tasks.py::list_validator_kinds`). No namespace filter.
- **Rationale**: a validator kind that Infrahub adds later is counted with no code change. The generic has `restricted_namespaces=["Core"]`, so the schema accepts a kind that inherits from it only in the Core namespace, and no kind with a customer-defined name can appear. A test that registered a kind outside Core failed with `Generic node 'CoreValidator' has restricted namespaces: ['Core']`.
- **Alternatives considered**: a fixed list of the six kinds. A kind added later would be counted only after the list is updated.

### R8a. A failed read of the kinds must null only `validators_started`

[CLAUDE RECOMMENDED – based on FR-014 and on how `utils.py::safe_metric` is used for every other value]

- **Problem**: in the working tree, `tasks.py::DefaultActivityGatherer.gather` calls `list_validator_kinds()` before it gathers the activity. `tasks.py::AnonymousTelemetryGatherer.gather` runs the whole activity gatherer through `safe_metric`, so a failed read of the kinds makes every value of `activity_24h` `null`, including the logins and the branch counts that existed before the change. FR-014 and SC-005 require that only `validators_started` is `null`.
- **Decision**: pass the reader of the kinds into the activity gather instead of its result. `task_manager.py::gather_activity_24h` takes `read_validator_kinds: Callable[[], list[str]]`, and `task_manager.py::count_started_validators` takes the same reader, calls it first, then counts each kind. `gather_activity_24h` runs `count_started_validators` through `safe_metric`, so a failed read of the kinds gives `None` for the map and the other values are gathered as before. A failed count of one kind still gives `None` for that kind only.
- **Where the reader reads the schema**: through the database object, which is the rule for new code on a daily task (`dev/knowledge/backend/query-pattern.md`, section "Accessing schema"). `tasks.py::list_validator_kinds` takes `db` and calls `db.schema.get_schema_branch(...)`. The factory `tasks.py::build_anonymous_telemetry_gatherer` binds the database to that function and passes the resulting reader to `tasks.py::DefaultActivityGatherer`, so the gatherer builds no collaborator during a run (changed after the review of 2026-11-27; before it, the gatherer took `db` and built the reader in `gather`). `tasks.py::AnonymousTelemetryGatherer` and its constructor stay as they are.
- **Alternatives considered**:
  - A `try`/`except` around `list_validator_kinds()` with named exceptions: a second place that decides what a failure looks like, with its own list of exceptions to keep current.
  - `safe_metric(asyncio.to_thread(list_validator_kinds))`: runs an in-memory read in a thread only to make it awaitable.
  - Leaving the code as it is and removing the rule from the specification: a failure of a new read would then remove values that the report sent before the change.

## R9. The three definition counts come from one existing query on the default branch

- **Decision**: `database.py::count_definitions` runs `queries.py::CountNodesByKindsQuery` once for `CoreArtifactDefinition`, `CoreCheckDefinition` and `CoreGeneratorDefinition` on the default branch, and fills in `0` for a kind that the query returns no row for. `tasks.py::gather_feature_information` runs it through `safe_metric` and sets the three keys to `None` together when it fails.
- **Rationale**: the owner of the telemetry code chose exact numbers for the new keys. One query for three kinds of one shape follows the rule that several queries of one shape are merged into one.
- **Consequence**: `features` holds two kinds of count. The existing keys use `utils.py::count_nodes`, which counts the graph vertices with the label on every branch, deleted nodes included. The type of `features` widens from a map of whole numbers to a map of whole numbers or `null`; no existing key can be `null`, because the existing counts are not run through `safe_metric`: a failure in one of them stops the whole report, as before the change.
- **Alternatives considered**:
  - The label count that the existing keys use: not exact, and it does not go down after a deletion.
  - Changing every key in `features` to the count on the default branch: changes values that the data warehouse already stores.

## R10. The node totals use one count of artifact targets and one new query used twice

- **Decision**:
  - `artifact_target`: `NodeManager.count` on the generic `CoreArtifactTarget` (`database.py::count_artifact_targets`). It returns `0` when no kind inherits from the generic.
  - `with_artifact`, `with_generated_artifact`, `generated_artifact`: `queries.py::CountNodesWithOutputQuery` with the output kind `CoreArtifact` and the content attribute `storage_id`.
  - `with_generator_instance`: the same query with the output kind `CoreGeneratorInstance` and no content attribute.
- **How the query works**: it starts from the nodes with the label of the output kind, keeps the ones that are active on the branch, follows the relationship to the target node, keeps the active relationship and the active target, and, when a content attribute is given, reads the latest value of that attribute. It returns three numbers: the targets, the targets with at least one output that has content, and the outputs that have content. The relationship identifier is read from the schema: the `object` relationship of the output kind (`artifact__node` for artifacts, `generator__node` for generator instances). An attribute counts as set when its value is not null and not the constant `NULL_VALUE`.
- **Rationale**:
  - Infrahub creates the artifact node with status `Pending` before the first generation runs, so an artifact node can exist with no generated content. A test on `storage_id` separates the two cases.
  - A test on the status `Ready` would miss an artifact whose latest generation failed: it has status `Error` and still holds the content of an earlier run.
  - Infrahub keeps one generator instance per generator definition and target and creates it the first time the generator runs for that target (`generators/tasks.py::_define_instance`), so the instance marks the nodes a generator has run for.
- **Checked**: the query was run on a test Neo4j and returned the expected counts in 16 checks: two artifacts on one node, an artifact with no stored content, a deleted artifact, a deleted generator instance, a deleted node, a node with instances of two generator definitions, an instance in status `Pending` or `Error`, and an artifact or instance created on another branch. A first version of the query, for artifacts only, also passed checks for stored content that a later generation replaced, for content stored after the artifact was created, and for an artifact deleted on another branch only.
- **Two clauses that no test guards**: the query checks that the output node and the target node are themselves active (their latest `IS_PART_OF` edge). On 2026-11-27 each check was removed in turn and the 14 tests of `backend/tests/component/telemetry/test_database.py` still passed. The delete of a node and a kind migration also mark the relationship edges of the node as deleted, so the check on the relationship already leaves these nodes out. The two checks decide the result only for a deleted node that keeps an active relationship edge, a state that no test builds. They are kept. If the profile of T038 shows that they cost time, removing them is an option.
- **Measured on 2026-11-29** (task T038) on the deployment of task T037 (R5): Neo4j 2026.05.0 Enterprise in Docker with its default page cache of 512 MiB, on a host with 8 CPUs. The graph was loaded in three steps with people of a kind that inherits from `CoreArtifactTarget`. Each person has 3 artifacts, 2 of them with a `storage_id`, and 1 generator instance. All artifacts belong to one artifact definition and all generator instances to one generator definition. Each read was run 3 times as the report runs it, and its query text and parameters were run 3 times with `PROFILE`:

  | Read | 2,006 artifact targets | 10,006 artifact targets | 50,006 artifact targets |
  |------|------------------------|-------------------------|-------------------------|
  | Size of the graph | 131,048 vertices, 6,024 artifacts, 2,020 generator instances | 563,048 vertices, 30,024 artifacts, 10,020 generator instances | 2,723,521 vertices, 150,024 artifacts, 50,020 generator instances |
  | `count_artifact_targets` | 53,980 database hits, 17 to 60 ms | 253,980 database hits, 81 to 168 ms | 1,254,116 database hits, 386 to 396 ms |
  | `count_nodes_with_output` for artifacts | 789,957 database hits, 220 to 439 ms | 3,933,673 database hits, 801 to 1,161 ms | 19,653,879 database hits, 4,049 to 4,081 ms |
  | `count_nodes_with_output` for generator instances | 139,443 database hits, 50 to 166 ms | 691,459 database hits, 172 to 329 ms | 3,451,537 database hits, 927 to 932 ms |

  - The database hits grow in proportion to the graph: about 131 for each artifact and about 69 for each generator instance. On the largest graph the three reads took about 5.4 seconds together.
  - The two reads of `count_nodes_with_output` start from the artifact nodes or the generator instance nodes by label, so their cost follows the number of those nodes and not the number of all nodes. For artifacts, the two largest parts of the plan are the read of the `storage_id` value, about 9.3 million of the 19.7 million hits, which reads the 8 attributes of each artifact to find one, and the filter on the two relationship edges, 4.5 million hits.
  - The read of `count_artifact_targets` did not start from the artifact targets in these three graphs. Its plan started from the index on the `from` property of the `IS_PART_OF` edges, read the edge of every node in the graph, about 251,000 nodes in the largest graph, and then kept the artifact targets: about 5 database hits for each node of the graph. Before the load, with 6 artifact targets, the plan had 43 database hits. So the cost of this read can follow the number of all nodes.
  - On the largest graph the store was larger than the page cache: each run had between 140,000 and 210,000 page cache misses. The two smaller graphs had none.
  - Limits of the measurement: one host, which other work also used; a graph with no history, no deleted node and one branch; every artifact in one definition. A `PROFILE` run gets its own plan, which can differ from the plan of the report.
  - At measurement time the reads had no time limit. The owner approved the 60-second Neo4j query timeout on 2026-12-01, described below.
- **Changed on 2026-11-30**: the query filtered the two edges of a path with one list predicate, `all(r IN [r1, r2] WHERE <branch filter>)`, in the read of the relationship and in the read of the `storage_id` value. Neo4j split the predicate into several terms and read the properties of the two edges again for each term. The query now has one branch filter for each edge, and the counts are the same. Measured with `PROFILE` on a test Neo4j 2026.05.0 with 2,000 targets, 6,400 artifacts and 2,666 generator instances, where 200 artifacts have 8 changes of value, 150 are deleted and 400 are on another branch: the artifact read went from 792,561 to 540,961 database hits, 32 % fewer, and the generator instance read from 183,959 to 119,975, 35 % fewer. The three graphs of 2026-11-29 no longer exist, so the table above holds the figures of the query before this change, and the largest graph was not measured again.
  - [CLAUDE RECOMMENDED – superseded by the owner's decision of 2026-12-01] Add no time limit in this change. The cost grows in proportion to the number of artifacts, so a deployment with ten times as many artifacts needs about 40 seconds for the artifact read, once a day. A time limit would report `null` for exactly the largest deployments.
- **Decided on 2026-12-01**: all four new graph reads set `GRAPH_QUERY_TIMEOUT_SECONDS`, 60 seconds, on Neo4j query execution. This includes the definition counts from R9 as well as these three reads. `NodeManager.count` and `Query.count` now forward an optional `timeout_seconds`, so the artifact-target count keeps the same query. Server timeouts become `QueryTimeoutError`; `safe_metric` reports the affected values as `null` and collection continues. The limit covers server execution, not connection acquisition. Large deployments whose queries exceed the limit report unknown values for those reads.
- **Consequence**: artifacts and generator instances are branch-local (`BranchSupportType.LOCAL`), so only the ones created on the default branch are counted, and a merge does not copy them. The total of nodes with a generator instance includes a node whose only run failed or has not finished. A generator definition with `execute_after_merge: false` does not run after a merge (`generators/tasks.py::run_generator_definition` skips it for a run that a merge starts), so the instances of its runs inside proposed changes stay on the source branches. Its nodes are counted only after the generator has run for them on the default branch, which a user or a trigger rule with a generator action can start (`actions/models.py` passes the branch of the event to the generator run). This was read in the code and not run.
- **Alternatives considered**:
  - One row per concrete kind with the kind name: needs names that a customer defined.
  - Fixed counts for named device kinds: customers can name these kinds differently.
  - Two query classes, one per output kind: the two reads differ only by the kind, the relationship identifier and the content attribute.

## R11. The new values go inside the existing blocks, under the same payload format version

- **Decision**: run rows and validator counts in `activity_24h`, node totals in `database.node_count`, definition counts in `features`. `constants.py::TELEMETRY_VERSION` stays `20260628`.
- **Rationale**: every addition is a new key, and no existing field is renamed, removed, or changes type or meaning. The last three additive changes to the report were sent the same way. The receiving endpoint has not been checked with a new version, and a flag in the data warehouse compares against exactly `20260628`.
- **Consequence**: `activity_24h` held only whole numbers and now also holds one list and one map. The reader finds the reports that contain the new values by `infrahub_version`.
- **Alternatives considered**: one new top-level block for all new values. It needs a block name chosen now that the 1.13 framework may rename, and it mixes values for the previous day with values for the current state.

## R12. Every new number is a whole number

- **Decision**: `runs` and `run_seconds` are integers; the report sends no average and no median.
- **Rationale**: an average is a float, and a float with a whole-number value fails the checksum check of the receiving endpoint. The task manager cannot sort or filter runs by run time, so a median would need every run of the day read 200 at a time. The reader computes the average from the two figures, and sums can be added up across days.

## R13. The change adds about 3.6 KB at most to the request body

- **Measured** with made-up values on the real report model. The existing blocks differ per deployment, for example the list of work pools and the list of database servers, so the sizes are those of one made-up report:
  - Before the change: 3,892 bytes
  - With the change and no run row: 4,342 bytes
  - With rows for 5 workflows in one end state and 2 in a second: 4,955 bytes
  - When all 8 calls fail: 5,018 bytes
  - Largest possible, 8 workflows each in 4 end states: 7,489 bytes
- **Checked on 2026-11-29** (task T039) against a local copy of the receiving service, started with its development server from its repository at commit `b3b140e`.
  - The deployment of task T037 sent its report to the local copy, which answered with status 200. The stored report has the send status `sent`.
  - Three more reports were accepted. Each was built from that stored report with `models.py::TelemetryData` and sent with the envelope and the checksum of `tasks.py::send_telemetry_push`:
    - The stored report, unchanged.
    - The largest report: 32 run rows, and `null` for one validator kind, for the three definition counts and for four node totals. The request body had 6,979 bytes.
    - The report of a day on which every new read of the task manager failed: 8 run rows with null figures and a null `validators_started`. The request body had 4,435 bytes.
  - The records that the service stored hold the run rows and the `null` values unchanged.
  - A report with a wrong checksum was rejected with status 400, so each accepted report had the checksum that the service computes from the data it received.
  - The service checks the envelope, the deployment id and the checksum. It does not check the keys inside `data`, and its code sets no limit on the size of the body.
  - The service stores each accepted report as one JSON file in a storage bucket. It starts the write and answers with status 200 without waiting for it. `dev/knowledge/backend/telemetry.md` now lists what the service checks.
  - The checksum check gives one more rule for a later change. A map key that is a whole number written as text, for example `"42"`, was rejected with status 400: JavaScript writes such a key before the other keys of the map. No new key has this form: the keys of `validators_started` are kind names, and the keys of a run row are fixed.
  - Not checked: the models of the data warehouse that read the stored reports.
- **Sent to the production endpoint on 2026-11-30** (task T039), after the owner of the telemetry code approved one request:
  - The stored report of 2026-11-29 (R5) was sent once, with the envelope and the checksum of the stored report. The request body had 4,976 bytes. It held 12 run rows and the map `validators_started`.
  - The deployment of task T037 produced the report. It was built from the branch before the change of 2026-11-30 to two of the graph reads (R10).
  - The endpoint answered with status 200. Status 200 shows that the report passed the checks of the service: the envelope, the deployment id and the checksum. It does not show that the file was stored, because the service answers before the write ends.
  - Not sent to the production endpoint: the largest report and the report of a day with failed reads. A report with 32 run rows, and a report with `null` in the new keys, were accepted by the local copy only.
  - Not checked: whether the production endpoint runs the code of commit `b3b140e`, whether it stored the file, and how the models of the data warehouse read the report that was sent.
- The same body is stored in each deployment every day.

## R14. Documentation that the change updates

- `dev/knowledge/backend/telemetry.md`: the new values, the two ways of counting in `features` and `database.node_count`, the day a run belongs to, and the exception to the `null` rule for run rows.
- `docs/docs/deploy-manage/run-observe/telemetry.mdx`: the size of a daily report, "approximately 4-8 KB" in place of "approximately 3-5 KB".
- `docs/docs/faq/faq.mdx`: the entry about what telemetry Infrahub sends lists generator runs, transformations rendered through the API and proposed change pipeline runs. It needs no line about names, because the report sends none. After the review of 2026-12-01 the entry also lists the started validators per kind, the three definition counts and the five totals on the default branch.
- `changelog/+telemetry-usage-counts.added.md`: one fragment of type `added`.
- Not changed: the spec files of the earlier telemetry storage feature in `dev/specs/infp-471-local-telemetry-storage/` still state "3-5 KB". They are the record of that feature.

## R15. Existing behaviour that the change leaves as it is

- `tasks.py::gather_feature_information` does not run the existing counts through `safe_metric`, so a failure in one of them stops the whole report. Only the three new counts go through `safe_metric`.
- `database.py::count_user_nodes` leaves out the kinds that inherit from `CoreGroup`.
- `tasks.py::AnonymousTelemetryGatherer` and its constructor are not changed.

## R16. Acceptance scenarios that have no test of their own yet

[CLAUDE RECOMMENDED – based on the acceptance scenarios of the specification and on the tests in the working tree]

Closed on 2026-11-26, after this entry was written: tasks T010, T023 to T026, T029 and T030 added a test for each scenario below, and task T027 made the change of R8a. The entry is kept as the record of what was missing.

The tests in the working tree cover the run rows, the window, the validator counts, the five node totals, the definition counts and two failure cases (every run history read fails; the read of artifacts and generator instances fails). These scenarios are not covered:

- User Story 2, scenario 2: no test produces a report on a schema with customer-defined kinds and asserts that the serialized report contains none of their names.
- User Story 2, scenarios 1 and 3: `test_tasks.py::test_gather_full_payload_fields_present` asserts the two new `activity_24h` fields and does not assert the five new `node_count` keys or the three new `features` keys in the full report.
- User Story 3, scenario 3: no test has an artifact in status `Error` that holds stored content.
- User Story 4, scenario 1: the run history read fails for one workflow while the others succeed.
- User Story 4, scenario 3: the count fails for one validator kind while the others succeed.
- User Story 4, scenario 4: the read of the validator kinds fails. This also needs the change of R8a.
- User Story 4, scenario 5: the read behind the artifact totals fails alone. The existing test fails the artifact read and the generator instance read together, because both use the query name `count-nodes-with-output`.
- User Story 4, scenario 6: the read of the definition counts fails.

How to make one read fail without a mock:

- For the task manager: a unit test in `backend/tests/unit/telemetry/test_task_manager.py` builds a real `PrefectClient` with `httpx_settings={"transport": httpx.MockTransport(handler)}`. The handler answers `GET /csrf-token` with status 404, answers status 500 for one workflow name or one kind label, and answers a valid body for the others. The handler uses status 500 because the client tries a request again after status 408, 429, 502 or 503. A script run during the critique of 2026-11-26 built such a client and showed that the code in the working tree already returns the row with null figures for the failed workflow and `None` for the failed kind, so acceptance scenarios 1 and 3 of User Story 4 lack a test and not code.
- For the graph database: `tests/helpers/db_query_failer.py::FailingQueryInfrahubDatabase` fails a query by name. The definition counts use the query name `count-nodes-by-kinds`. To fail the artifact read alone, a subclass in the test module fails `count-nodes-with-output` only when the parameters contain `content_attribute`.

## R17. The ended runs of a deleted branch are missing from the run rows

This limit no longer applies. Since 2026-12-31, `branch-purge-tasks` replaces the branch tag of the ended runs and deletes none of them (`task_manager/flow_run/branch_cleanup.py::BranchFlowRunDetacher.detach_for_branch`), so the run rows include the runs of a deleted branch. The text below describes the code before that change.

Found by the review of the pull request on 2026-11-26 and read in the code. Confirmed on 2026-11-29 on the deployment of task T037 (R5): a third proposed change added 4 runs of `run-generator-as-check`, 5 of `git-repository-check-artifact-create` and 5 of `git-repository-run-user-check`. Within one minute after its branch was deleted, the rows of the three workflows were back at their earlier numbers of runs, and the row of `proposed-changed-pipeline` kept its 3 runs.

- **Fact**: when a branch is deleted, the trigger `branch/triggers.py::TRIGGER_BRANCH_DELETED_PURGE_TASKS` starts a workflow that deletes every ended flow run tagged with that branch (`task_manager/flow_run/branch_cleanup.py::BranchFlowRunPurger.purge_for_branch`). The run history reads the stored flow runs, so a deleted run is not counted.
- **Which workflows**: seven of the 8 reported workflows tag their run with the branch. `proposed-changed-pipeline` adds no branch tag.
- **Consequence**: the runs of a branch that is deleted before the report for that day runs are in no row. A proposed change whose branch is deleted after the merge, by a person or by the setting `delete_branch_after_merge` (off by default), loses its rows of `run-generator-as-check`, `git-repository-check-artifact-create` and `git-repository-run-user-check`. The counts from events are kept, so the computed number of unchanged artifact generations can be below zero.
- **Decision in this change**: none. The specification, the contract and the knowledge doc state the limit.
- **Options for the owner of the telemetry code** [CLAUDE RECOMMENDED – based on the facts above]:
  - Accept the limit for the patch release, and read the activity inside proposed changes from `validators_started` and `proposed-changed-pipeline`, which are not affected.
  - Count the runs inside proposed changes from events in a later change. Events are not deleted with the branch.
  - Keep the purge from deleting the runs of the 8 workflows until the report has read them. This changes the purge and is not a telemetry-only change.

## R18. Decisions of 2026-11-27 after the speckit review

The review left three findings open. The owner of the telemetry code decided to apply all three.

- **The log line of a failed read names the read.**
  - Built: `utils.py::safe_metric` takes a required `metric` argument and logs it with the type and the text of the exception. Each of its 23 call sites passes the path of the value in the report, for example `activity_24h.workflow_runs.generator-run`.
  - Checked: a code search of the organization on GitHub finds `safe_metric` only in `opsmill/infrahub`. The search covers the default branch of the repositories that the token can read, so it does not prove that Infrahub Enterprise has no caller.
- **A response of the event count route with an unexpected shape is a failed read.**
  - Built: `task_manager.py::count_windowed_event` and `task_manager.py::count_windowed_unique_resources` validate the response as a list of `task_manager.py::EventCountBucket`. Every caller reads them through `safe_metric`, so such a response gives `null` for the 8 older event counts, for `unique_logins` and for each kind of `validators_started`. Before, it gave `0` and no log line.
  - Left as it was: `task_manager.py::gather_prefect_events`. The `prefect.events` totals are typed as whole numbers with no `null`, and the read is outside `safe_metric`, so a strict parse there would stop the whole report.
- **Each new read of the task manager has a deadline.**
  - Built: `task_manager.py::read_within_deadline` stops waiting after `TASK_MANAGER_READ_DEADLINE_SECONDS`, 60 seconds, and the 8 run history reads and the count per validator kind go through it. A read that is given up is reported like any failed read. The 14 new reads delay the report by at most about 14 minutes when the task manager does not answer.
  - The value: 60 seconds is the default request timeout of the Prefect client, so an unanswered read gets one full attempt and no retry. A read that the task manager answers takes far less.
  - Not changed, by a decision of the owner on 2026-11-27: the 11 older reads of the task manager in `task_manager.py::gather_activity_24h` (the logins, the check, artifact and branch counts, and the webhook counts) keep no deadline. Each can still take about 7 minutes when it gets no answer, so the report can still be about 77 minutes late.
  - A timeout that the read raises by itself before the deadline is passed on unchanged, so the log does not report it as the deadline.

## Checks before the pull request is merged

[CLAUDE RECOMMENDED – based on the critique of 2026-11-26, `tasks.py::send_telemetry_push` and principle V of `dev/constitution.md`]

- The telemetry endpoint accepts a report with the new values: a body of the largest size (32 run rows), a list of rows and a map inside `activity_24h`, and `null` inside `features`. When the endpoint rejects a report, `tasks.py::send_telemetry_push` marks the stored report as failed, and the data warehouse receives none of its values, the existing ones included. No setting turns the new values off in a released version.
  - State on 2026-11-29: a local copy of the receiving service accepted the report of a deployment, the largest report and the report of a day with failed reads (R13).
  - Done on 2026-11-30: the owner of the telemetry code approved one request to the production endpoint. The stored report of 2026-11-29, with 12 run rows, was sent, and the endpoint answered with status 200 (R13). A report with 32 run rows, and a report with `null` in the new keys, were accepted by the local copy only.
- The two reads of `database.py::count_nodes_with_output` and the read of `database.py::count_artifact_targets` are run with `PROFILE` on the largest dataset available, and the time and the database hits are recorded in R10. The owner approved a 60-second Neo4j query timeout on 2026-12-01, so a timed-out read is reported as `null` through `safe_metric` (R10).
  - Done on 2026-11-29 on a test graph with 50,006 artifact targets, 150,024 artifacts and 50,020 generator instances (R10). The query timeout was approved on 2026-12-01 (R10).
- The workflows are run once for real on a local deployment, with work that succeeds and work that fails, inside and outside a proposed change, and the rows are compared with R5 ([quickstart.md](quickstart.md)).
  - Done on 2026-11-29: the 8 workflows ran, and the end states are the ones that R5 lists.
  - Done on 2026-11-30: the stored report for that day held the same 12 run rows as the task manager, and its validator counts equal the started events of the day (R5). It also showed that two validator kinds are always `0` (R7).
  - Repeatable since 2026-11-30 (task T057): `backend/tests/integration_docker/test_telemetry_usage_counts.py` runs the same steps on a test deployment with two API servers and two task workers, and compares the run rows and the validator counts with fixed numbers. The test reads a window that ends at the time of the read, because a report covers the previous UTC day; the report that the daily workflow stores is not part of the test.

## Questions for the owner of the telemetry code

- Is it acceptable for the patch release that the runs of a deleted branch are missing from the run rows (R17)? If not, the design needs a new decision. A release with the change of 2026-12-31 (R17) keeps these runs in the rows.
- Does the 1.12 change need the number of failed generators, failed artifact generations and failed checks inside a proposed change? None of the 8 run history reads returns them (R5). The existing `checks_failed` counts failed validators, and one validator covers every target of one definition. If the answer is yes, the design needs a new decision.
- The public FAQ entry about what telemetry Infrahub sends says: "This information is used as aggregated analysis to better understand what and how to improve the project." Does the sentence still describe how the new counts are used? FR-031 covers the list of values and not this sentence.
- Does Infrahub Enterprise call `task_manager.py::gather_activity_24h`, build its own activity gatherer, or run generators, artifact generations or checks through a flow with another name? `gather_activity_24h` gains a required parameter, and so does `utils.py::safe_metric` (R18). No checkout of the Enterprise repository was available to check.
- Which of the two check figures does the analyst use: one run of `git-repository-run-user-check`, or one started `CoreUserValidator`? The report sends both.
- Answered on 2026-12-01: `validators_started` is `0` for `CoreDataValidator` and `CoreSchemaValidator` in every report, because Infrahub sends no started event for the two kinds. The two keys stay with this limit stated (R7).

## Open items that block nothing in this change

- Whether the 1.13 framework keeps the paths `activity_24h.workflow_runs` and `activity_24h.validators_started` and the new keys in `database.node_count`. If it moves a value, the data warehouse reads two paths for it.
- How long the task manager keeps flow runs. The knowledge doc says about 7 days. The manual `infrahub tasks flush` command, which keeps 30 days by default, deletes flow runs; the deletion of a branch does not (R17). The report reads one day.
