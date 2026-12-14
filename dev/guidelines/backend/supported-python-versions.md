# Supported Python Versions

> Part of: `dev/guidelines/backend/` | Related: [Python Coding Standards](python.md)

Read the supported Python versions from the files that define them, listed below, and link to this
page instead of writing the versions into a doc, a skill or a comment. A copy of the range goes
stale on the next change of the range, and nothing fails when it does.

## Where the versions are defined

Each Python package of this repository declares its own range in its `pyproject.toml`, and a CI job
runs its tests on each version of that range.

| Package | Supported versions | CI job that runs each version |
|---------|--------------------|-------------------------------|
| `infrahub-server`, the backend | `requires-python` in `pyproject.toml` | `backend-tests-unit` in `.github/workflows/ci.yml` |
| `infrahub-testcontainers` | `requires-python` in `python_testcontainers/pyproject.toml` | `backend-testcontainers-unit` in `.github/workflows/ci.yml` |
| Python SDK | `requires-python` in `python_sdk/pyproject.toml` | the CI of `opsmill/infrahub-sdk-python` |

The Infrahub image runs one version of that range, set by `PYTHON_VER` in `development/Dockerfile`.
Most CI jobs run the version set by `PYTHON_VERSION` in `.github/workflows/define-versions.yml`.

## Code that `infrahub-testcontainers` uses

Write code that `python_testcontainers` uses for the lowest version that its `requires-python`
allows, which can be lower than the lowest version of the backend.

- Ruff reports syntax that this version does not have, from `target-version` in
  `python_testcontainers/pyproject.toml`. For example, the `type` statement and the `class C[T]`
  generic syntax need Python 3.12.
- Ruff does not report a name of the standard library that this version does not have, such as
  `datetime.UTC` before Python 3.11. Only the `backend-testcontainers-unit` job of that version
  fails on it.

## Changing the supported versions

Change these together, in the pull request that adds or removes a version of a package:

- in the `pyproject.toml` of the package:
  - `requires-python`;
  - the `Programming Language :: Python :: 3.<minor>` classifiers;
  - `target-version` of ruff, which follows the lowest version.
- for the backend only:
  - `python-version` of `[tool.ty.environment]` in `pyproject.toml`, which follows the lowest
    version;
  - the `backend-unit-python-3.<minor>` flags in `.github/codecov.yaml`.
- the matrix of the CI job of the package in `.github/workflows/ci.yml`.
- the lock file of the package: run `uv lock` in the repository root, and in `python_testcontainers/`
  for `infrahub-testcontainers`.
- the user documentation that states the requirement, such as the prerequisites in
  `docs/docs/development-resources/testcontainers.mdx` for `infrahub-testcontainers`.
- a changelog fragment: `removed` when a version is dropped, `added` when one is added.

To change the version that the image runs, change `PYTHON_VER` in `development/Dockerfile` and
`tasks/shared.py`, the base image of `.devcontainer/Dockerfile`, `PYTHON_VERSION` in
`.github/workflows/define-versions.yml`, and the base image in
`docs/docs/deploy-manage/install-configure/production-deployment/container-image-variants.mdx`.

Then search for a copy that this list misses, and replace a copy in a doc, a skill or a comment by
a link to this page:

```bash
git grep -nF '<version>' -- ':!*.lock' ':!CHANGELOG.md' ':!changelog' ':!docs/docs/release-notes' \
  ':!dev/specs' ':!docs/archive' ':!python_sdk'
```
