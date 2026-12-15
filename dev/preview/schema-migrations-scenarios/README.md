# Schema migrations preview scenarios

Do not merge this folder. It exists only so that a preview instance of the schema migrations views
has data to show. Remove it, and the `dev/preview/**` entries in `pyproject.toml`, before any of the
schema migrations work is merged.

These scripts load sample data, schema changes, merges and staged schema changes into an Infrahub
instance, with one branch for each case the schema migrations views must show.

## Load the scenarios

Run the loader from the repository root against an instance that holds no data yet, or only Infrahub's demo data:

```bash
INFRAHUB_ADDRESS=https://<preview> INFRAHUB_API_TOKEN=<token> ./dev/preview/schema-migrations-scenarios/load.sh
```

- `INFRAHUB_ADDRESS` is the address of the instance. Without it, the loader uses `http://localhost:8000`.
- `INFRAHUB_API_TOKEN` is required. To get one, sign in to the instance, open the
  account menu, select **Account settings**, open the **Tokens** tab and create a token. The loader
  stops before it sends anything when the token is missing or when the address does not answer.
- The loader runs each script with `uv run --no-project --with httpx --with pyyaml python`, so it needs
  `uv` and `curl`, but not the project's environment or its submodules.
- The loader stops at the first script that fails. To resume, run it again with `FROM=<script>`, for
  example `FROM=31_staged_ready.py`.
- The loader leaves out `sc-long-history`, because its 55 schema loads take a long time. Add it with
  `WITH_LONG_HISTORY=1`. To resume it after load `N`, run
  `uv run --no-project --with httpx --with pyyaml python dev/preview/schema-migrations-scenarios/10_long_history.py N`.

Run one loader at a time, and do not load schemas on the instance while it runs. When two schema
loads ran at the same time on a local stack, the API worker exceeded the gunicorn timeout, gunicorn
stopped it and Infrahub did not record the load.

Run the loader once per instance. The scripts create nodes and schema changes without checking for
earlier runs, so a second run adds duplicates or fails.

### On an instance with the demo data

- When main already holds `models/base`, `00_load_base.py` loads nothing.
- The seed reuses the continents, countries, organizations and tags whose names already exist, and puts
  racks and devices only into the 12 sites it creates.
- The demo data is not changed on main or on the demo branches, with these exceptions:
  - The merges of `sc-left-out` and `sc-merged` add attributes and change labels and descriptions of
    kinds that the demo nodes use. Main removes `LocationSite.address`, which no demo site holds a value for.
  - On the branch `sc-merge-refused`, every device without a description gets one, the demo devices
    included, because a unique attribute counts empty values as duplicates. The merge of that branch is
    refused, so main keeps the demo devices unchanged.
- Validations and migrations on sites and devices also count the demo sites and devices, so their counts
  of nodes and failing nodes are higher than on an empty instance.

## Branches to open

| Branch | What it shows |
| --- | --- |
| `schema-edits` | Two schema loads: one adds `timezone` to sites, one removes `contact` with `state: absent`. |
| `sc-failed` | Two applied schema changes, then one that failed: a NumberPool attribute whose range is smaller than the number of racks in a site. |
| `sc-many-operations` | One schema change with 57 operations of six types, then a kind rename (`DcimPowerFeed` to `DcimPowerSupply`). An open proposed change. |
| `sc-derived-migrations` | A generic with 12 inheriting kinds, then attributes added to generics, so each change shows derived migrations on every kind. |
| `sc-left-out` | Merged through a proposed change. The merge left out operations on attributes that were already removed on the branch or on the default branch. |
| `sc-merged` | Merged directly; the merge applied its steps in both directions and passed its final validations. |
| `sc-merge-refused` | A merge refused by two failed validations before any step ran. |
| `sc-merge-rolled-back` | A merge rolled back because its final uniqueness validation failed on two nodes. |
| `sc-long-history` | 55 schema changes on one branch. Loaded only with `WITH_LONG_HISTORY=1`. |
| `sc-staged-ready` | A staged schema change whose impact passed, with migrations on the 36 racks. |
| `sc-staged-would-fail` | A staged schema change whose validations fail on existing nodes. |
| `sc-staged-deletes` | A staged schema change that removes attributes, a relationship and a kind that hold data. |
| `sc-staged-out-of-date` | A staged schema change whose impact is out of date, because nodes changed on the branch after it was calculated. |
| `sc-staged-schema-changed` | A staged schema change whose impact is out of date, because another schema load changed the branch after it was calculated. |
| `sc-staged-invalid` | A staged schema change whose operations no longer fit the branch's schema. |
| `sc-staged-many` | A staged schema change with more than 50 operations on a generic and 12 inheriting kinds. |
| `sc-staged-applied` | A staged schema change that passed and was applied. |
| `sc-staged-apply-failed` | A staged schema change whose impact passed but whose migration failed during the apply. |
| `sc-staged-apply-refused` | A staged schema change that would fail, whose apply was refused. |
| `sc-empty` | No schema change. |

`main` also holds the schema changes that the merges of `sc-left-out` and `sc-merged` copied onto it.

## Pages to open

- The Schema migrations page for a branch: `/schema-migrations?branch=<branch>`.
- The schema migrations tab of a branch: `/branches/<branch>/schema-migrations`.
- The proposed changes, under `/proposed-changes`: the merged one of `sc-left-out` and the open one of
  `sc-many-operations`. Open a proposed change, then its **Schema migrations** tab.

## Known limits

- The before-merge results come from the backend branch `ifc-3714-before-merge-static-result`, which
  returns a static sample. Only some schema changes match that sample, so the result on the default
  branch does not describe every branch.
- The scripts were written against a local stack. It is not known how long they take on a preview
  instance.

## Scripts

`lib.py` holds the REST and GraphQL helpers and builds schema documents from `models/base`.
`python lib.py <branch> '<query>'` runs a GraphQL query on a branch.

Two scripts print what the loader created and are not part of the run:

- `22_show_merge.py <branch> ...` prints the latest merge of each branch, with its steps and left-out
  operations. The loader runs it once at the end of the merges.
- `23_verify.py [<branch> ...]` prints the schema changes of each branch with their status, operations,
  steps and migrations.
