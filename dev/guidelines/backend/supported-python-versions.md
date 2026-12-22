# Supported Python Versions

> Part of: `dev/guidelines/backend/` | Related: [Python Coding Standards](python.md)

Read the supported Python versions from the files that define them, listed below. In an internal
doc, a skill or a comment, link to this page instead of writing the versions: a copy of the range
goes stale on the next change of the range, and nothing fails when it does.

Two kinds of text keep their versions:

- User documentation under `docs/`: it states the requirement for users and cannot link to `dev/`.
  Change it with the range, as the list below says.
- A sentence that states how Python itself behaves at a version, such as a function that a version
  added: it stays true when the range changes.

## Where the versions are defined

Each Python package of this repository declares its own range in its `pyproject.toml`, and a CI job
runs its unit tests on each version of its matrix. A range without an upper bound, such as the one
of `infrahub-testcontainers`, also allows versions that the matrix does not test yet.

| Package | Supported versions | CI job that runs the unit tests on each version of its matrix |
|---------|--------------------|-------------------------------------------------|
| `infrahub-server`, the backend | `requires-python` in `pyproject.toml` | `backend-tests-unit` in `.github/workflows/ci.yml` |
| `infrahub-testcontainers` | `requires-python` in `python_testcontainers/pyproject.toml` | `backend-testcontainers-unit` in `.github/workflows/ci.yml` |
| Python SDK | `requires-python` in `python_sdk/pyproject.toml` | the CI of `opsmill/infrahub-sdk-python` |

The Infrahub image runs one version of the backend's range, set by `PYTHON_VER` in
`development/Dockerfile`. The other CI jobs, the component, integration and end-to-end tests
included, run only the version set by `PYTHON_VERSION` in `.github/workflows/define-versions.yml`.

The backend installs the SDK from `python_sdk`, so the backend's range must stay inside the SDK's.

## Code that `infrahub-testcontainers` uses

Write code that `python_testcontainers` uses for the lowest version that its `requires-python`
allows, which can be lower than the lowest version of the backend.

- Syntax: ruff reports syntax that this version does not have, from `target-version` in
  `python_testcontainers/pyproject.toml`. For example, the `type` statement and the `class C[T]`
  generic syntax need Python 3.12.
- Standard library: ruff does not report a name that this version does not have, such as
  `itertools.batched`, which Python 3.12 added. The `backend-testcontainers-unit` job on that
  version fails only when a test runs the line that uses it, and the job runs only when the
  testcontainers files or a workflow change. Run the tests locally on that version:
  `uv run --directory python_testcontainers --python <lowest version> pytest --rootdir=. -c pyproject.toml tests`.

## Changing the supported versions

Change these together, in the pull request that adds or removes a version of a package. Add a
version to the SDK before the backend, and drop one from the backend before the SDK.

- In the `pyproject.toml` of the package:
  - `requires-python`.
  - The `Programming Language :: Python :: 3.<minor>` classifiers.
  - `target-version` of ruff, which follows the lowest version.
- For the backend only:
  - `python-version` of `[tool.ty.environment]` in `pyproject.toml`, which follows the lowest
    version.
  - The `backend-unit-python-3.<minor>` flags in `.github/codecov.yaml`.
- The matrix of the CI job of the package in `.github/workflows/ci.yml`.
- The lock file of the package: run `uv lock` in the repository root, and in `python_testcontainers/`
  for `infrahub-testcontainers`.
- The user documentation that states the requirement, such as the prerequisites in
  `docs/docs/development-resources/testcontainers.mdx` for `infrahub-testcontainers`.
- When a version is dropped, the code that only that version needed: dependency markers such as
  `python_version<='3.<minor>'`, and local copies of standard library functions.
- A changelog fragment: `removed` when a version is dropped, `added` when one is added.
- Infrahub Enterprise installs the backend in its own workspace and keeps its own range and unit
  test matrix inside the backend's range. When you change the backend's range, announce the change to
  the Infrahub Enterprise maintainers so they make the same change.

To change the version that the image runs, first add it to the backend's range. Then change:

- `PYTHON_VER` in `development/Dockerfile` and `tasks/shared.py`.
- The base image of `.devcontainer/Dockerfile`.
- `PYTHON_VERSION` in `.github/workflows/define-versions.yml`.
- The `python-version` of `.github/workflows/keyword-scan.yml` and
  `.github/workflows/update-sdk-compatibility-docs.yml`.
- The base image and the `python-3.<minor>` package names in
  `docs/docs/deploy-manage/install-configure/production-deployment/container-image-variants.mdx`.

Then search for a copy that these lists miss:

```bash
git grep -nF '<version>' -- ':!*.lock' ':!CHANGELOG.md' ':!changelog' ':!docs/docs/release-notes' \
  ':!dev/specs' ':!docs/archive' ':!python_sdk'
```
