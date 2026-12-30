# Implementation report: pull request 4, sources from profiles and object templates

- **Feature**: owners and sources of nodes, attributes and relationships (advanced RBAC, phase P1), storage option E
- **Jira**: [INFP-753](https://opsmill.atlassian.net/browse/INFP-753)
- **Spec directory**: `dev/specs/infp-753-rbac-owners-option-e`
- **Pull request**: [#12094](https://github.com/opsmill/infrahub/pull/12094) (draft), branch `gma-infp753-target-sources`
- **Base**: pull request 3 ([#11922](https://github.com/opsmill/infrahub/pull/11922), branch `rbac-phase1-implementation-ifc3629-m9nt1`, head `a529a624b9`)
- **Head commit**: `d019c7a4ac`. The pushed head of #12094 is `38e8a04ace`. The 7 commits after it wait for the approval of the push.
- **Status**: DONE for this repository. Every task of pull request 4 in tasks.md is ticked, except T171, which goes into the pull request on the SDK repository. The review of #12094 found 4 problems, and the branch fixes all of them.

## 1. Outcome

- A profile and an object template give sources to their nodes, to the attributes and to the relationships of their nodes, with `target_sources` and `target_field_sources` in `node_metadata`. The outputs of the same names read them. These inputs refuse a profile.
- Infrahub stores the given sources as `HAS_SOURCE` edges from the target `LineageSet` vertices. The diff, the conflicts, the merge and the rebase treat them as the given owners, under the reserved names `node_metadata__target_sources` and `<field>__target_sources`.
- The profile that wins a value gives the list: its given sources and itself. A list of sources has no order. A relationship gets a list only when the profile gives sources to it. The profile of highest priority that gives node sources gives the list of the node, unless the node holds a list that a user set.
- A list goes away with the value or the peers that it belongs to: when a user changes them, or when no profile of the node sets them.
- A `sources` list that a user gives to an attribute or to the node and that holds a profile is refused, unless it is the list that this profile gives in the same write. For an attribute, that profile must set the value.
- At the creation from a template, the node, each attribute whose value the template copies and each relationship whose peers it copies get the given sources and the template. A holder that the create set keeps its sources, also when the user sent `sources: []`. Components get the same lists from their subtemplates.
- A change of the given sources of a profile refreshes its nodes. A merge or a rebase that changes them refreshes all the nodes of the profile. When a change of a profile starts the batch refresh, the refresh gets the ID of the profile, so it clears the lists of that profile on the nodes that the profile dropped, also when the profile is deleted.
- `dev/knowledge/backend/ownership-given-sources.md` describes these rules. `ownership.md`, `ownership-graphql.md`, `diff-conflicts.md` and `templates.md` link to it.

## 2. Commit ledger

The rebases onto the moves of #11922 changed the hashes of the first 9 commits. The table gives the current hashes.

| Tasks | Commit | Notes |
|---|---|---|
| T172 | `34d226e7ea` | `HolderKey` accepts sources on a target set. The changelog and the diff name these lists `node_metadata__target_sources` and `<field>__target_sources`. |
| T176 | `9f9df58b35` | The diff did not list the given sources, so a merge and a rebase did not copy them. The diff now reads them. The ownership merge and rebase scenarios run for the given sources. |
| T169, T170 | `eb8e6089e6` | GraphQL schema change, approved before the code. The frontend types are regenerated. |
| T173 | `081d11d71b` | The applier plans the lists, and each write that applies profiles stores them after the save of the node. |
| T187 | `e55da6b25b` | The decision of 2026-12-17. An existing test used a profile as the source of a group name; it uses a repository now. |
| T174 | `3f276bc529` | Also stores the lists that the profiles of a subtemplate give to a component. An attribute of the template whose value comes from a profile of the template takes the list of that profile, also when the profile gives no source. |
| T175 | `7772323c31` | The change is in `profiles/gather.py` and `profiles/replay.py`. `profiles/models.py` needed no change. |
| T177 | `9414bb7780` | GraphQL tests with a sync account and a repository as sources. |
| Docs | `38e8a04ace` | A new knowledge page, and updates to four others. |
| Review finding 1 | `63b3cc57ee` | `target_sources` and `target_field_sources` refuse a profile. |
| Review finding 4 | `fb9344aca3` | The template copy skips each holder that the user sent, also with no source. |
| Review finding 2 | `a8feafb2ae` | The check of the sources that a user sends covers the node list. It is renamed to `check_sent_sources`. |
| Review finding 3 | `e547eff6db` | The batch refresh flow takes the `profile_id` parameter, and the applier takes `known_profile_ids`. |
| Review docs | `351e0aa21a` | Corrections to the dev docs that the review found. |
| Review of #11922 | `000cc49a9b`, `d019c7a4ac` | Two upsert fixes from the review of #11922, made in another session and cherry-picked here. See section 4. |

## 3. Tasks not completed

- T171: the SDK part, in a new SDK pull request on top of [opsmill/infrahub-sdk-python#1621](https://github.com/opsmill/infrahub-sdk-python/pull/1621). It is not started.
- T149: the changelog fragments, in one step at the end of the stack. Pull request 4 adds no fragment.

## 4. Review of #12094

The review skill of the repository ran on [#12094](https://github.com/opsmill/infrahub/pull/12094) at `38e8a04ace`. It found 4 important problems. A temporary test reproduced each one before the fix, and the temporary test was not committed. The user chose the fix of each problem on 2026-12-17.

| Problem | Decision of the user | Test that fails without the fix |
|---|---|---|
| 1. A template that gives a profile as a field source makes the node read the attribute as set by a profile. No profile of the node sets it, so the next update resets the value. | Refuse a profile in `target_sources` and `target_field_sources`. | `test_given_sources_refuse_a_profile` (4 cases) |
| 2. A user node list that holds a profile of the node is replaced at the next update, so the other sources are lost. | Refuse it, as for an attribute (T187), unless it is the list that the profile gives. | `test_node_sources_that_hold_the_profile_must_be_its_list` (2 refused cases) |
| 3. A profile that drops a node from its own side, or a deleted profile, leaves its node list and relationship lists on the node, because the batch refresh does not know that profile. | The profile mutation passes its ID to the batch refresh, and the applier treats it as a known profile. | `test_refresh_clears_the_sources_of_the_profile_that_starts_it` (2 cases) |
| 4. A user `sources: []` on a create from a template is replaced by the list of the template. | `[]` keeps the holder without a list. | `test_create_keeps_the_sources_that_it_sets[no_source]` |

- A user cannot send a relationship list in a node mutation, so problem 2 has no relationship case.
- The first test for problem 3 passed without the fix: its profile also set a relationship, and the link stored the profile ID, so the applier found the profile anyway. The committed test uses a profile that sets no relationship.
- The review also found doc problems. The dev docs are corrected in `351e0aa21a`. The external docs (`docs/docs`) do not describe the given sources yet. They are in the scope of T148.
- The `REVIEW.md` of `stable` asks for a benchmark when a query or the work for each request changes. No benchmark under `backend/tests/query_benchmark/` covers the new reads. The `REVIEW.md` of this branch does not have this rule.

The two upsert fixes of `000cc49a9b` and `d019c7a4ac` come from the review of #11922:

- An upsert of a GraphQL query that updated a stored query kept the old analysis of the query. The analysis now runs on each update path of the upsert, on a copy of the input.
- An upsert of an IP address or an IP prefix wrote the default namespace into the user input. An upsert by ID with no namespace moved a node of another namespace to the default namespace. This also happens on `develop`. The upsert now checks the namespace on a copy.
- The 7 new tests of these fixes fail with the code before them and pass with it.

## 5. Test runs

All runs used `uv run pytest -n 2 -q <path>` on 2026-12-17, with testcontainers, one suite at a time. Each new rule has a mistake check: a change that breaks the rule made at least one new test fail.

| Suite | Last run on | Result |
|---|---|---|
| `backend/tests/component/graphql/test_mutation_graphqlquery.py` | `d019c7a4ac` | 10 passed |
| `backend/tests/component/permissions` | `d019c7a4ac` | 79 passed, 1 xfailed |
| `backend/tests/component/graphql/mutations` | `d019c7a4ac` | 267 passed |
| `backend/tests/component/graphql/profiles` | `d019c7a4ac` | 73 passed |
| `backend/tests/component/graphql/metadata` | `d019c7a4ac` | 123 passed |
| `backend/tests/component/templates` | `d019c7a4ac` | 54 passed |
| `backend/tests/component/profiles` | `d019c7a4ac` | 42 passed |
| `backend/tests/component/core/ownership` | `351e0aa21a` | 199 passed |
| `backend/tests/functional/templates` | `351e0aa21a` | 24 passed |
| `backend/tests/component/core/node` | `351e0aa21a` | 68 passed |
| `backend/tests/unit/permissions/change_check` | `351e0aa21a` | 35 passed |
| `backend/tests/unit/profiles` | `351e0aa21a` | 17 passed |
| `backend/tests/unit/workers` | `351e0aa21a` | 53 passed |
| `backend/tests/functional/profiles/test_profile_refresh_batching.py` | `e547eff6db` | 10 passed. The other 30 tests of `backend/tests/functional/profiles` passed in the run before the update of this file. |
| `backend/tests/component/graphql/test_mutation_create_object_template.py` | T174 fix | 10 passed |
| `backend/tests/unit/trigger` | T175 | 24 passed |
| `backend/tests/component/core/merge/test_post_merge.py` | T175 | 4 passed |
| `backend/tests/component/computed_attribute/test_coalesced_recompute_python.py` | T175 | 14 passed |
| `backend/tests/unit/core` | T174 | 4256 passed, 10 xfailed |
| `backend/tests/unit/graphql` | T187 | 328 passed |

On `d019c7a4ac`, `ruff check` (without the two scripts of the last limit), `ruff format --check` and `ty` pass. `uv run invoke docs.lint` and `uv run invoke docs.validate` pass on `351e0aa21a`.

## 6. Limits and open points

- Each profile apply reads the given sources of the profiles of the node with one more query, for the profiles that the reader did not read before.
- The applier clears the list of a relationship or of the node that a profile no longer gives only on the profile refresh and on a write that changes the profiles of the node. A write that changes the profiles, the `InfrahubProfilesRefresh` mutation, and a batch refresh that a change of a profile starts find a profile that the node lost before. After a rebase, the batch refresh of the nodes whose profiles the branch changed (`profile_refresh_node_ids` in `core/branch/tasks.py`) gets no profile ID. No test covers a merge or a rebase that drops a node from a profile.
- The check of a user list reads the labels of the IDs with one query, on a write that sends the sources of an attribute or of the node.
- The `objects-profiles-refresh-multiple` flow takes a new optional `profile_id` parameter, and an override of `NodeProfilesApplier.apply_profiles` must accept `known_profile_ids`. No subclass exists in this repository.
- PD-17 stays open: the inputs accept given sources for a field that the profile or the template does not set, and these sources apply to nothing.
- No test covers a template that gives sources to a field that a later schema change removed. The copy skips that field with the same check as the copy of the owners.
- One run of `backend/tests/component/graphql/mutations` had 5 failures with `DatabaseError` in `test_schema_dropdown_and_enum_history.py`. The file passed alone (11 tests) and in each later run of the folder (267 tests). The cause is not known, and the log of that run was not kept.
- `uv run invoke lint` fails on ruff errors in two benchmark scripts under `dev/specs/ifc-2167-placeholder-automations/benchmark-data/`. They come from `develop` ([#12015](https://github.com/opsmill/infrahub/pull/12015)), not from this branch.
- Not run: the frontend unit tests (no Chromium on the machine), and a check on a running stack.
