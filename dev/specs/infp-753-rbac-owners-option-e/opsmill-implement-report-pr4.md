# Implementation report: pull request 4, sources from profiles and object templates

- **Feature**: owners and sources of nodes, attributes and relationships (advanced RBAC, phase P1), storage option E
- **Jira**: [INFP-753](https://opsmill.atlassian.net/browse/INFP-753)
- **Spec directory**: `dev/specs/infp-753-rbac-owners-option-e`
- **Branch**: `gma-infp753-target-sources`, based on pull request 3 ([#11922](https://github.com/opsmill/infrahub/pull/11922), branch `rbac-phase1-implementation-ifc3629-m9nt1`, head `45e90bf380`)
- **Head commit**: `60c1078ccb`
- **Status**: DONE for this repository. Every task of pull request 4 in tasks.md is ticked, except T171, which goes into the pull request on the SDK repository. The branch is not pushed yet.

## 1. Outcome

- A profile and an object template give sources to their nodes, to the attributes and to the relationships of their nodes, with `target_sources` and `target_field_sources` in `node_metadata`. The outputs of the same names read them.
- Infrahub stores the given sources as `HAS_SOURCE` edges from the target `LineageSet` vertices. The diff, the conflicts, the merge and the rebase treat them as the given owners, under the reserved names `node_metadata__target_sources` and `<field>__target_sources`.
- The profile that wins a value gives the list: its given sources, then itself. A relationship gets a list only when the profile gives sources to it. The profile of highest priority that gives node sources gives the list of the node, unless the node holds a list that a user set.
- A list goes away with the value or the peers that it belongs to: when a user changes them, or when no profile of the node sets them.
- A `sources` list that a user gives to an attribute and that holds a profile is refused, unless that profile sets the value in the same write and the list is its list.
- At the creation from a template, the node, each attribute whose value the template copies and each relationship whose peers it copies get the given sources, then the template. A holder that the create set keeps its sources. Components get the same lists from their subtemplates.
- A change of the given sources of a profile refreshes its nodes. A merge or a rebase that changes them refreshes all the nodes of the profile.
- `dev/knowledge/backend/ownership-given-sources.md` describes these rules. `ownership.md`, `ownership-graphql.md`, `diff-conflicts.md` and `templates.md` link to it.

## 2. Commit ledger

| Tasks | Commit | Notes |
|---|---|---|
| T172 | `ed2b86db17` | `HolderKey` accepts sources on a target set. The changelog and the diff name these lists `node_metadata__target_sources` and `<field>__target_sources`. |
| T176 | `964df19893` | The diff did not list the given sources, so a merge and a rebase did not copy them. The diff now reads them. The ownership merge and rebase scenarios run for the given sources. |
| T169, T170 | `60c5442af6` | GraphQL schema change, approved before the code. The frontend types are regenerated. |
| T173 | `d922133880` | The applier plans the lists, and each write that applies profiles stores them after the save of the node. |
| T187 | `d37f85153e` | The decision of 2026-12-17. An existing test used a profile as the source of a group name; it uses a repository now. |
| T174 | `46a1c6cc02` | Also stores the lists that the profiles of a subtemplate give to a component. An attribute of the template whose value comes from a profile of the template takes the list of that profile, also when the profile gives no source. |
| T175 | `74c3116554` | The change is in `profiles/gather.py` and `profiles/replay.py`. `profiles/models.py` needed no change. |
| T177 | `3f274ddb2a` | GraphQL tests with a sync account and a repository as sources. |
| Docs | `60c1078ccb` | A new knowledge page, and updates to four others. |

## 3. Tasks not completed

- T171: the SDK part, in a new SDK pull request on top of [opsmill/infrahub-sdk-python#1621](https://github.com/opsmill/infrahub-sdk-python/pull/1621). It is not started.
- T149: the changelog fragments, in one step at the end of the stack. Pull request 4 adds no fragment.

## 4. Test runs

All runs used `uv run pytest -n 2 -q <path>` on 2026-12-17, with testcontainers, one suite at a time. Each new rule has a mistake check: a change that breaks the rule made at least one new test fail.

| Suite | Last run after | Result |
|---|---|---|
| `backend/tests/component/graphql/profiles` | T174 fix | 70 passed |
| `backend/tests/component/templates` | T174 fix | 53 passed |
| `backend/tests/functional/templates` | T174 fix | 24 passed |
| `backend/tests/component/core/node` | T174 fix | 68 passed |
| `backend/tests/component/graphql/test_mutation_create_object_template.py` | T174 fix | 10 passed |
| `backend/tests/component/profiles` | T175 | 40 passed |
| `backend/tests/unit/profiles` | T175 | 17 passed |
| `backend/tests/unit/trigger` | T175 | 24 passed |
| `backend/tests/component/core/merge/test_post_merge.py` | T175 | 4 passed |
| `backend/tests/component/computed_attribute/test_coalesced_recompute_python.py` | T175 | 14 passed |
| `backend/tests/component/core/ownership` | T174 | 199 passed |
| `backend/tests/component/graphql/metadata` | T174 | 119 passed |
| `backend/tests/functional/profiles` | T174 | 40 passed |
| `backend/tests/component/graphql/mutations` | T174 | 267 passed |
| `backend/tests/unit/core` | T174 | 4256 passed, 10 xfailed |
| `backend/tests/component/permissions` | T187 | 67 passed, 1 xfailed |
| `backend/tests/unit/graphql` | T187 | 328 passed |

`ruff check`, `ruff format --check`, yamllint and `ty` pass. `uv run invoke docs.validate` passes.

## 5. Limits and open points

- Each profile apply reads the given sources of the profiles of the node with one more query, for the profiles that the reader did not read before.
- The applier clears the list of a relationship or of the node that a profile no longer gives only on the profile refresh and on a write that changes the profiles of the node. Only a write that changes the profiles finds a profile that the node lost before.
- The check of a user list reads the labels of the IDs with one query, on a write that sends the sources of an attribute.
- PD-17 stays open: the inputs accept given sources for a field that the profile or the template does not set, and these sources apply to nothing.
- No test covers a template that gives sources to a field that a later schema change removed. The copy skips that field with the same check as the copy of the owners.
- One run of `backend/tests/component/graphql/mutations` had 5 failures with `DatabaseError` in `test_schema_dropdown_and_enum_history.py`. The file passed alone (11 tests) and in a second run of the folder (267 tests). The cause is not known, and the log of that run was not kept.
- `uv run invoke lint` fails on ruff errors in two benchmark scripts under `dev/specs/ifc-2167-placeholder-automations/benchmark-data/`. They come from `develop` ([#12015](https://github.com/opsmill/infrahub/pull/12015)), not from this branch.
