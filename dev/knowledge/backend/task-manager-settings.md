# Task Manager Settings

> Part of: `dev/knowledge/backend/` | Related: [Task Manager Retention](task-manager-retention.md),
> [Asynchronous Tasks](async-tasks.md), [Task Workers](task-workers.md)

Infrahub's configuration is the only place where a Prefect setting that Infrahub owns is written.
A Prefect plugin reads the configuration in every process and sets the `PREFECT_*` variables, so the
API server, the task workers, the task manager and its background services apply the same values.
The image and the compose files carry none of these variables. The Helm chart includes a copy of the
upstream `prefect-server` chart: when the background services run in their own Deployment, it sets the
messaging, ordering, lease storage and migration variables of `task_manager.distributed` to the values
that Infrahub derives.

## Behaviour

| Situation | What happens |
|---|---|
| A process imports Prefect with `PREFECT_PLUGINS_ENABLED=1`, which the image sets | Prefect calls `prefect_plugin/hooks.py::setup_environment` before any other Prefect code runs. The hook loads the whole configuration from the file `INFRAHUB_CONFIG` names, else `infrahub.toml`, and from the environment, and returns the variables. Prefect writes them to `os.environ` and rebuilds its settings |
| The configuration is invalid | The hook prints the errors like `config.load_and_exit` and exits 1, whatever Prefect's strict mode is. Any other error in the hook stops the process only with `PREFECT_PLUGINS_STRICT=1`, which the image sets |
| A setting of a section that `config.py` builds at import, such as `main.size`, is invalid | Importing `infrahub.config` already fails, so Prefect logs `Failed to load plugin infrahub` and goes on without it, and the Infrahub process stops on the same error when it imports its configuration |
| A Prefect source already sets a derived setting: the environment under any name Prefect accepts, a `.env` file, `prefect.toml`, `pyproject.toml` or the active profile | The setting is left as it is. Each component logs one warning per Infrahub setting that the value replaces, at its start. A value equal to the derived one, or one that replaces a value Infrahub fixes, logs nothing |
| The environment holds a `PREFECT_*` name that no Prefect setting reads | Each component logs a warning that the variable has no effect. Names that Prefect reads outside its settings models are not checked (`sources.py::_PREFIXES_NOT_IN_SETTINGS`), nor are the variables that Kubernetes adds to a pod for a Service, such as `PREFECT_SERVER_PORT` for a Service named `prefect-server` |
| Infrahub derives a variable that the installed Prefect does not read | `UnknownPrefectVariableError` stops the process, and `test_every_variable_that_infrahub_derives_is_a_setting_of_the_installed_prefect` fails first. Update `prefect_plugin/variables.py` in the Prefect upgrade |
| A process starts a child process | The child inherits the written variables and the list of their names in `INFRAHUB_PREFECT_PLUGIN_VARIABLES`. The hook removes the listed variables before it reads Prefect's sources, so only an operator's variables count as set |
| Prefect did not run the plugin (the variable is not set, as in the test suite) | Prefect keeps its own defaults, and each component logs `environment.py::PLUGIN_NOT_RUN_WARNING` at its start |
| Prefect is first imported in a thread that runs an event loop, as when `uvicorn --factory` imports the task manager | Prefect logs `Failed to initialize plugins: Already running asyncio in this thread` and runs no plugin. The task manager factory and the start of the API server then run Infrahub's plugin themselves; see [Import order](#import-order) |
| A component starts | The API server, the task worker, the task manager and the background services log the warnings, and one line with the count of settings and a fingerprint (`PrefectEnvironment.summary`). Two components with the same configuration log the same fingerprint. The fingerprint leaves out connection URLs, which can hold a password |

## What Infrahub derives

`prefect_plugin/variables.py::derive_prefect_variables` is the whole list. It returns the same
variables in every process, because a setting that only the task manager reads is harmless in a
worker, and one list is what makes the components comparable.

| Source | Prefect variables |
|---|---|
| `workflow.address`, `port`, `tls_enabled` | `PREFECT_API_URL` |
| `workflow.worker_polling_interval` | `PREFECT_WORKER_QUERY_SECONDS` |
| `main.size` | The publisher batch size of Prefect's Redis messaging, and the read and write batch sizes of the event persister, the task run recorder and the triggers service (`BATCH_SIZES`). The size is a setting of the whole deployment, so tuning that has nothing to do with Prefect can read it too. `medium-data` takes the batch sizes of `medium`, and `large-data` those of `large` |
| `task_manager.retention` | The four variables in [Task Manager Retention](task-manager-retention.md#settings-and-their-translation) |
| `task_manager.distributed` | Redis as messaging broker, messaging cache, event ordering and concurrency lease storage, and no database migration or block registration at the start of Prefect |
| `cache`, with `task_manager.distributed` | `PREFECT_REDIS_MESSAGING_URL` on Redis database 1 and `PREFECT_SERVER_DOCKET_URL` on database 2, built from the cache connection, including a Sentinel URL and its TLS options |
| Values that Infrahub fixes | The flow heartbeat frequency, the maximum of related resources per event, the unlimited flow run parameter size, and the timeout and pool size of the task manager database |

- Add a derived variable in `variables.py` and nowhere else. An `ENV PREFECT_*` line in the
  Dockerfile, a compose file or a chart reaches only the containers that carry it.
- Give a derived variable its `setting` when an Infrahub setting decides its value, so that the
  warning names what an operator's Prefect variable replaces. Leave it out for a value that
  Infrahub fixes.
- Prefect reads the discrete connection settings of its Redis messaging only when no URL is set.
  `PREFECT_REDIS_MESSAGING_HOST` therefore also replaces the derived URL
  (`DerivedVariable.also_replaced_by`). The port, database, username, password and TLS setting do not
  (`DerivedVariable.overrides`): without a host, Prefect would apply them to `localhost`. Infrahub
  writes the URL and logs that they have no effect, with the cache setting that applies instead.
- The database connection (`PREFECT_API_DATABASE_CONNECTION_URL`) stays a raw Prefect variable: it
  differs per deployment and only the task manager processes use it.

## Reading a Prefect limit

Read a limit that the task manager enforces from Prefect's settings, never from a copied literal or
from `os.environ`: the settings follow every source and every name Prefect accepts.

- `events/limits.py::get_prefect_max_related_resources` reads
  `server.events.maximum_related_resources`.
- `task_manager/limits.py::prefect_api_page_limit` reads `server.api.default_limit`, and the factory
  of the task service passes it to the reader.

In a test, change such a limit with `prefect.settings.temporary_settings`. `monkeypatch.setenv`
has no effect, because Prefect builds its settings when it is imported.

## Import order

Prefect runs its plugins during its first import, and the hook imports `infrahub.config`. A module
that is still being imported cannot be imported by the hook, and `infrahub.log` imports Prefect
while `infrahub.config` loads. So `infrahub/__init__.py` imports Prefect before any other Infrahub
module starts loading. `test_prefect_runs_the_plugin_whichever_package_a_process_imports_first`
runs each order in a fresh process.

The hook runs before `infrahub.cli` enters its Prefect settings context, so the context copies
settings that already hold the derived values.

Prefect runs its plugins in an event loop that it starts for them, and it cannot start one in a
thread that already runs a loop. `uvicorn --factory` imports the application inside its loop, so
Prefect then logs the failure and keeps its own settings. `prefect_plugin/startup.py::ensure_plugin_ran`
covers this case: `create_infrahub_prefect` and `server.py::app_initialization` call it first, and it
runs the hook directly when plugins are enabled and Infrahub's did not run. It also raises an error
of the hook that Prefect only logged. Start the task manager with gunicorn and its uvicorn worker,
as the compose files and the charts do: gunicorn imports the application before the loop starts,
so Prefect runs the plugin itself and logs no failure.

`prefect_server/app.py` is also mounted alone into a stock Prefect container by the test helpers.
Keep its module-level imports free of `infrahub`: the functions that Infrahub's own task manager
calls import what they need.

## Processes of the task manager

| Process | Command | Role |
|---|---|---|
| API | `gunicorn -k uvicorn.workers.UvicornWorker 'infrahub.prefect_server.app:create_infrahub_prefect()'` | Loads the configuration, logs the settings, and serves Prefect's API with Infrahub's routes |
| Background services | `infrahub tasks background-services` | Runs Prefect's services, which delete old records, in their own process |

- With `task_manager.distributed`, the API process does not run the services
  (`create_app(webserver_only=True)`), and it migrates the database and registers the blocks under
  `lock.GLOBAL_TASKMGR_INIT_LOCK`, because several API processes start at the same time.
- `create_infrahub_prefect` decides on the migration from Prefect's settings, not from
  `task_manager.distributed`, so a deployment that still sets
  `PREFECT_API_DATABASE_MIGRATE_ON_START=false` and `PREFECT_API_BLOCKS_REGISTER_ON_START=false`
  itself behaves the same. `PREFECT__SERVER_WEBSERVER_ONLY` still turns the services off, because
  Prefect reads it.
- `infrahub_testcontainers` keeps the raw Prefect variables in its compose files, because the same
  files run older images that have no plugin.

## Key Locations

| Component | Location |
|-----------|----------|
| Hook, startup warnings | `backend/infrahub/prefect_plugin/hooks.py` |
| What the plugin did in this process | `backend/infrahub/prefect_plugin/state.py` |
| Run of the plugin where Prefect could not run it | `backend/infrahub/prefect_plugin/startup.py` |
| Derived variables | `backend/infrahub/prefect_plugin/variables.py` |
| Precedence, warnings, fingerprint | `backend/infrahub/prefect_plugin/environment.py` |
| Settings that Prefect's own sources supply | `backend/infrahub/prefect_plugin/sources.py` |
| Settings | `backend/infrahub/task_manager/settings.py::TaskManagerSettings`, `backend/infrahub/config.py::WorkflowSettings`, `backend/infrahub/config.py::MainSettings.size` |
| Entry point | `pyproject.toml`, `[project.entry-points."prefect.plugins"]` |
| Plugin switches of the image | `development/Dockerfile` |
