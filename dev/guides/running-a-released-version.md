# Running a released version locally

Start a released version of Infrahub from a checkout of this repository, next to the stacks that
are already running, for example to reproduce a report on the version it names. Then remove that
stack and no other.

## Start the version

From the root of the checkout:

```bash
docker compose ls
docker manifest inspect registry.opsmill.io/opsmill/infrahub:<version>
INFRAHUB_BUILD_NAME=<unique name> INFRAHUB_IMAGE_VER=<version> uv run invoke demo.start --wait
```

- `docker compose ls`: lists the stacks that are already up. Note them before you start a new one
- `docker manifest inspect`: checks that the registry has the image of that version. When it fails,
  do not start the stack: the `server` and `task-worker` services of
  `development/docker-compose.yml` have a `build` section, so `demo.start` builds an image from the
  current checkout and tags it with the requested version. That stack runs the code of the checkout,
  not the released version. A GitHub release can exist without its image in the registry
- `INFRAHUB_IMAGE_VER`: the tag of the `registry.opsmill.io/opsmill/infrahub` image, which is the
  Git tag without its `infrahub-v` prefix (`infrahub-v1.12.5` gives `1.12.5`). Without it, the stack
  runs `latest`
- `INFRAHUB_BUILD_NAME`: the Docker Compose project name, which prefixes every container and volume
  of the stack. Without it, the project takes the name of the checkout directory, so two stacks
  started from the same checkout share their containers and volumes
- `--wait`: returns once every service is healthy

`demo.start` combines the compose files of the current checkout with the image of the requested
version. `curl -s http://localhost:<server port>/api/info` returns the `version` that runs.

## Run next to another stack

The stack publishes two ports on the host. Set both to free ports when another stack uses them:

| Port | Service | Variable |
|------|---------|----------|
| 8000 | API server and web interface | `INFRAHUB_SERVER_PORT` |
| 6362 | Neo4j backup | `INFRAHUB_DB_BACKUP_PORT` |

```bash
INFRAHUB_BUILD_NAME=<unique name> INFRAHUB_IMAGE_VER=<version> \
  INFRAHUB_SERVER_PORT=18000 INFRAHUB_DB_BACKUP_PORT=16362 \
  uv run invoke demo.start --wait
```

- `INFRAHUB_SERVER_PORT` is read by `development/docker-compose.default.yml`. When
  `development/docker-compose.override.yml` exists, it replaces that file, and the server port is
  the one the override file sets
- With `INFRAHUB_DEBUG=true`, the observability services also start and publish fixed ports (for
  example 3100, 9090 and 3500) that no variable changes. Leave it unset next to another stack

## Start from the tag when the current compose files fail

The compose files of the current checkout can depend on a service, a variable or a migration that
an older version does not have. When the stack does not start or does not become healthy, remove it
(see [Remove the stack](#remove-the-stack)) and start it again from a worktree of the version's tag:

```bash
git fetch --tags
git worktree add <directory outside the checkout> infrahub-v<version>
cd <directory outside the checkout>
git submodule update --init --recursive
INFRAHUB_BUILD_NAME=<unique name> INFRAHUB_IMAGE_VER=<version> \
  INFRAHUB_SERVER_PORT=<free port> INFRAHUB_DB_BACKUP_PORT=<free port> \
  uv run invoke demo.start --wait
```

Use the same ports as the first attempt when another stack runs.

Remove the stack from that worktree, then remove the worktree with `git worktree remove <directory>`.

## Remove the stack

From the checkout or the worktree that started the stack:

```bash
INFRAHUB_BUILD_NAME=<the same unique name> uv run invoke demo.destroy
docker compose ls
```

`demo.destroy` runs `docker compose down --remove-orphans --volumes` on the project that
`INFRAHUB_BUILD_NAME` names: it removes the containers and the volumes, so the data of the stack is
lost. Without `INFRAHUB_BUILD_NAME`, it removes the project named after the checkout directory,
which can be another stack started from this checkout. Check with `docker compose ls` that every
stack noted before the start is still up.
