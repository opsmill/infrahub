from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from invoke import Context, Exit, task
from invoke.runners import Result

if TYPE_CHECKING:
    from collections.abc import Callable
    from types import GenericAlias

    from infrahub.core.constants import Visibility
    from infrahub.core.schema.definitions.internal import SchemaAttribute, SchemaNode

from .shared import (
    INFRAHUB_DATABASE,
    NBR_WORKERS,
    PYTHON_PRIMITIVE_MAP,
    execute_command,
)
from .utils import ESCAPED_REPO_PATH, REPO_BASE

MAIN_DIRECTORY = "backend"
NAMESPACE = "BACKEND"

COMPONENT_TEST_DIRECTORY = f"{MAIN_DIRECTORY}/tests/component"

# Component test shards used by CI to run backend.test-component in parallel jobs.
# Directories listed here are run by their named shard; everything else falls into the
# "other" catch-all shard, which ignores exactly the directories assigned below so new
# test directories are picked up automatically. The partition is verified by
# backend.validate-component-shards.
#
# Shard names are labels, not a taxonomy: contents are balanced from measured CI
# durations so the jobs finish together, which is why suites unrelated to a shard's
# name sit in it. The catch-all is the one that grows; rebalance when it pulls ahead.
#
# Other repositories reuse these shards: announce any shard change to the Infrahub Enterprise maintainers.
COMPONENT_TEST_SHARDS: dict[str, list[str]] = {
    "graphql": ["graphql", "pools"],
    "core-diff": ["core/diff", "core/migrations", "core/changelog", "merge_recompute_coalescing", "api"],
    "core-schema": [
        "core/schema",
        "core/schema_manager",
        "core/constraint_validators",
        "core/ipam",
        "core/convert_object_type",
        "core/profiles",
        "core/node",
        "core/hierarchy",
        "core/graph",
        "core/merge",
        "computed_attribute",
    ],
    "resource-manager-git": ["core/resource_manager", "graphql/resource_manager", "git"],
}
COMPONENT_TEST_CATCHALL_SHARD = "other"


def _component_shard_targets(shard: str) -> str:
    """Build the pytest path arguments for a component test shard.

    The catch-all shard must be expressed with --ignore flags only: pytest drops an
    explicit child path when an ancestor path is also passed positionally. A named shard
    ignores the paths that other shards own inside its own paths, so those tests run once.

    Raises:
        ValueError: If the shard name is unknown.

    """
    if shard == COMPONENT_TEST_CATCHALL_SHARD:
        ignored = [path for paths in COMPONENT_TEST_SHARDS.values() for path in paths]
        ignore_args = " ".join(f"--ignore={COMPONENT_TEST_DIRECTORY}/{path}" for path in ignored)
        return f"{COMPONENT_TEST_DIRECTORY} {ignore_args}"
    if shard not in COMPONENT_TEST_SHARDS:
        valid_shards = ", ".join([*COMPONENT_TEST_SHARDS, COMPONENT_TEST_CATCHALL_SHARD])
        raise ValueError(f"Unknown component test shard '{shard}', expected one of: {valid_shards}")
    paths = COMPONENT_TEST_SHARDS[shard]
    owned_elsewhere = [
        other_path
        for other_shard, other_paths in COMPONENT_TEST_SHARDS.items()
        if other_shard != shard
        for other_path in other_paths
        if any(other_path.startswith(f"{path}/") for path in paths)
    ]
    targets = [f"{COMPONENT_TEST_DIRECTORY}/{path}" for path in paths]
    ignore_args = [f"--ignore={COMPONENT_TEST_DIRECTORY}/{path}" for path in owned_elsewhere]
    return " ".join([*targets, *ignore_args])


INTEGRATION_TEST_DIRECTORY = f"{MAIN_DIRECTORY}/tests/integration"

# Integration test shards run by CI in parallel jobs (see backend-tests-integration).
# Paths (directories or test files) listed here run under their named shard; everything
# else falls into the catch-all shard, which ignores exactly the paths assigned below so
# new test directories are picked up automatically. The partition is verified by
# backend.validate-integration-shards. Shard contents are sized from measured durations,
# rebalance when they drift apart.
#
# One test class runs on one xdist worker, so the slowest class of a shard is the floor
# of its duration: the named shard carries the longest git classes and fills its other
# workers with shorter files.
INTEGRATION_TEST_SHARDS: dict[str, list[str]] = {
    "a": ["git", "schema_lifecycle/test_generic_migrations.py"],
}
INTEGRATION_TEST_CATCHALL_SHARD = "b"


def _integration_shard_targets(shard: str) -> str:
    """Build the pytest path arguments for an integration test shard.

    The catch-all shard must be expressed with --ignore flags only: pytest drops an
    explicit child path when an ancestor path is also passed positionally.

    Raises:
        ValueError: If the shard name is unknown.

    """
    if shard == INTEGRATION_TEST_CATCHALL_SHARD:
        ignored = [path for paths in INTEGRATION_TEST_SHARDS.values() for path in paths]
        ignore_args = " ".join(f"--ignore={INTEGRATION_TEST_DIRECTORY}/{path}" for path in ignored)
        return f"{INTEGRATION_TEST_DIRECTORY} {ignore_args}"
    if shard not in INTEGRATION_TEST_SHARDS:
        valid_shards = ", ".join([*INTEGRATION_TEST_SHARDS, INTEGRATION_TEST_CATCHALL_SHARD])
        raise ValueError(f"Unknown integration test shard '{shard}', expected one of: {valid_shards}")
    return " ".join(f"{INTEGRATION_TEST_DIRECTORY}/{path}" for path in INTEGRATION_TEST_SHARDS[shard])


# ----------------------------------------------------------------------------
# Formatting tasks
# ----------------------------------------------------------------------------


def _format_ruff(context: Context) -> None:
    """Run ruff to format all Python files."""
    print(f" - [{NAMESPACE}] Format code with ruff")
    exec_cmd = f"uv run ruff format {MAIN_DIRECTORY} &&"
    exec_cmd += f"uv run ruff check --fix {MAIN_DIRECTORY}"
    with context.cd(ESCAPED_REPO_PATH):
        context.run(exec_cmd)


@task(name="format")
def format_all(context: Context) -> None:
    """Format all backend Python files with ruff."""
    _format_ruff(context)

    print(f" - [{NAMESPACE}] All formatters have been executed!")


# ----------------------------------------------------------------------------
# Testing tasks
# ----------------------------------------------------------------------------
@task
def ruff(context: Context) -> None:
    """Run ruff linter against backend Python files."""
    print(f" - [{NAMESPACE}] Check code with ruff")
    exec_cmd = f"uv run ruff check {MAIN_DIRECTORY}"

    with context.cd(ESCAPED_REPO_PATH):
        context.run(exec_cmd)

    exec_cmd = f"uv run ruff format --check --diff {MAIN_DIRECTORY}"
    with context.cd(ESCAPED_REPO_PATH):
        context.run(exec_cmd)


@task
def ty(context: Context) -> None:
    """Run ty type checker against project files."""
    print(f" - [{NAMESPACE}] Check code with ty")
    exec_cmd = "uv run ty check ."

    with context.cd(ESCAPED_REPO_PATH):
        context.run(exec_cmd)


@task
def lint(context: Context) -> None:
    """Run all backend linters (ruff, ty)."""
    ruff(context)
    ty(context)

    print(f" - [{NAMESPACE}] All tests have passed!")


@task(optional=["database"])
def test_component(context: Context, database: str = INFRAHUB_DATABASE, shard: str | None = None) -> Result | None:
    """Run backend component tests, optionally restricted to a single shard."""
    targets = _component_shard_targets(shard) if shard else f"{MAIN_DIRECTORY}/tests/component"
    with context.cd(ESCAPED_REPO_PATH):
        exec_cmd = f"uv run pytest -n {NBR_WORKERS} -v --cov=infrahub --durations=20 {targets}"
        if database == "neo4j":
            exec_cmd += " --neo4j"
        print(f"{exec_cmd}")
        return execute_command(context=context, command=f"{exec_cmd}")


@task
def validate_component_shards(context: Context) -> None:
    """Verify that the component test shards cover the full component test suite exactly once.

    Raises:
        RuntimeError: If test collection fails or the shards do not partition the full suite.

    """

    def collect(targets: str) -> list[str]:
        result = execute_command(
            context=context,
            command=f"uv run pytest --collect-only -qq -p no:cacheprovider {targets}",
            hide=True,
        )
        if result is None:
            raise RuntimeError(f"Failed to collect tests for: {targets}")
        return [line for line in result.stdout.splitlines() if line.startswith(f"{COMPONENT_TEST_DIRECTORY}/")]

    with context.cd(ESCAPED_REPO_PATH):
        full_suite = sorted(collect(COMPONENT_TEST_DIRECTORY))
        all_shards = [*COMPONENT_TEST_SHARDS, COMPONENT_TEST_CATCHALL_SHARD]
        sharded = sorted(test for shard in all_shards for test in collect(_component_shard_targets(shard)))

    if full_suite != sharded:
        full_set = set(full_suite)
        shard_set = set(sharded)
        missing = sorted(full_set - shard_set)
        duplicated = sorted({test for test in sharded if sharded.count(test) > 1} | (shard_set - full_set))
        msg = f"Component test shards do not match the full suite ({len(sharded)} vs {len(full_suite)} tests)."
        if missing:
            msg += f"\nMissing from all shards ({len(missing)}): " + ", ".join(missing[:10])
        if duplicated:
            msg += f"\nCollected more than once ({len(duplicated)}): " + ", ".join(duplicated[:10])
        raise RuntimeError(msg)

    print(
        f" - [{NAMESPACE}] Component test shards are consistent ({len(full_suite)} tests across {len(all_shards)} shards)"
    )


@task(help={"coverage": "Measure code coverage; pass --no-coverage for a faster run that reports none."})
def test_unit(context: Context, coverage: bool = True) -> Result | None:
    """Run backend unit tests."""
    with context.cd(ESCAPED_REPO_PATH):
        coverage_option = " --cov=infrahub" if coverage else ""
        exec_cmd = f"uv run pytest{coverage_option} {MAIN_DIRECTORY}/tests/unit"
        print(f"{exec_cmd}")
        return execute_command(context=context, command=f"{exec_cmd}")


@task(optional=["database"])
def test_core(context: Context, database: str = INFRAHUB_DATABASE) -> Result | None:
    """Run backend core component tests."""
    with context.cd(ESCAPED_REPO_PATH):
        exec_cmd = f"uv run pytest -n {NBR_WORKERS} -v --cov=infrahub {MAIN_DIRECTORY}/tests/component/core"
        if database == "neo4j":
            exec_cmd += " --neo4j"
        print(f"{exec_cmd}")
        return execute_command(context=context, command=f"{exec_cmd}")


@task(optional=["database"])
def test_integration(context: Context, database: str = INFRAHUB_DATABASE, shard: str | None = None) -> Result | None:
    """Run backend integration tests, optionally restricted to a single shard."""
    targets = _integration_shard_targets(shard) if shard else INTEGRATION_TEST_DIRECTORY
    with context.cd(ESCAPED_REPO_PATH):
        exec_cmd = f"uv run pytest -n {NBR_WORKERS} -v --cov=infrahub {targets}"
        if database == "neo4j":
            exec_cmd += " --neo4j"
        print(f"{exec_cmd=}")
        return execute_command(context=context, command=f"{exec_cmd}")


@task
def validate_integration_shards(context: Context) -> None:
    """Verify that the integration test shards cover the full integration test suite exactly once.

    Raises:
        RuntimeError: If test collection fails or the shards do not partition the full suite.

    """

    def collect(targets: str) -> list[str]:
        result = execute_command(
            context=context,
            command=f"uv run pytest --collect-only -qq -p no:cacheprovider --neo4j {targets}",
            hide=True,
        )
        if result is None:
            raise RuntimeError(f"Failed to collect tests for: {targets}")
        return [line for line in result.stdout.splitlines() if line.startswith(f"{INTEGRATION_TEST_DIRECTORY}/")]

    with context.cd(ESCAPED_REPO_PATH):
        full_suite = sorted(collect(INTEGRATION_TEST_DIRECTORY))
        all_shards = [*INTEGRATION_TEST_SHARDS, INTEGRATION_TEST_CATCHALL_SHARD]
        sharded = sorted(test for shard in all_shards for test in collect(_integration_shard_targets(shard)))

    if full_suite != sharded:
        full_set = set(full_suite)
        shard_set = set(sharded)
        missing = sorted(full_set - shard_set)
        duplicated = sorted({test for test in sharded if sharded.count(test) > 1} | (shard_set - full_set))
        msg = f"Integration test shards do not match the full suite ({len(sharded)} vs {len(full_suite)} tests)."
        if missing:
            msg += f"\nMissing from all shards ({len(missing)}): " + ", ".join(missing[:10])
        if duplicated:
            msg += f"\nCollected more than once ({len(duplicated)}): " + ", ".join(duplicated[:10])
        raise RuntimeError(msg)

    print(
        f" - [{NAMESPACE}] Integration test shards are consistent ({len(full_suite)} tests across {len(all_shards)} shards)"
    )


@task(optional=["database"])
def test_functional(context: Context, database: str = INFRAHUB_DATABASE) -> Result | None:
    """Run backend functional tests."""
    with context.cd(ESCAPED_REPO_PATH):
        exec_cmd = f"uv run pytest -n {NBR_WORKERS} -v --cov=infrahub {MAIN_DIRECTORY}/tests/functional"
        if database == "neo4j":
            exec_cmd += " --neo4j"
        print(f"{exec_cmd=}")
        return execute_command(context=context, command=f"{exec_cmd}")


@task(optional=["schema", "stager", "amount", "test", "attrs", "rels", "changes"])
def test_scale(
    context: Context,
    schema: Path = f"{ESCAPED_REPO_PATH}/backend/tests/scale/schema.yml",
    stager: str | None = None,
    amount: int | None = None,
    test: str | None = None,
    attrs: int | None = None,
    rels: int | None = None,
    changes: int | None = None,
) -> Result | None:
    """Run backend scale/performance tests."""
    args = []
    if stager:
        args.extend(["--stager", stager])

    if amount:
        args.extend(["--amount", amount])

    if test:
        args.extend(["--test", test])

    if schema:
        args.extend(["--schema", schema])

    if attrs:
        args.extend(["--attrs", attrs])

    if rels:
        args.extend(["--rels", rels])

    if changes:
        args.extend(["--changes", changes])

    with context.cd(ESCAPED_REPO_PATH):
        base_cmd = ["python", "backend/tests/scale/main.py"]
        cmd = " ".join(base_cmd + args)
        print(f"{cmd}")
        return execute_command(context=context, command=cmd)


@task(default=True)
def format_and_lint(context: Context) -> None:
    """Format and lint all backend Python files."""
    format_all(context)
    lint(context)


# ----------------------------------------------------------------------------
# Generate tasks
# ----------------------------------------------------------------------------


@task
def generate(context: Context) -> None:
    """Generate the internal backend models and the artefacts Infrahub produces for the Python SDK."""
    _generate_schemas(context=context)
    _generate_protocols(context=context)
    _generate_sdk_error_bindings(context=context)


GRAPHQL_QUERY_FILES = [
    "backend/infrahub/generators/graphql_queries/generator_instance_fetch.gql",
    "backend/infrahub/computed_attribute/graphql_queries/transform_fetch.gql",
]


def _generate_custom_graphql_types(context: Context) -> None:
    for gql_file in GRAPHQL_QUERY_FILES:
        execute_command(
            context=context,
            command=f"uv run infrahubctl graphql generate-return-types {gql_file} --schema schema/schema.graphql",
        )
        execute_command(context=context, command=f'uv run ruff check --fix "{Path(gql_file).parent}"')
        execute_command(context=context, command=f'uv run ruff format "{Path(gql_file).parent}"')


@task
def generate_custom_graphql_types(context: Context) -> None:
    """Generate Pydantic models from .gql query files using infrahubctl."""
    _generate_custom_graphql_types(context=context)


@task
def validate_generated(context: Context, docker: bool = False) -> None:  # noqa: ARG001
    """Validate that generated schemas and protocols are committed to Git."""
    _generate_schemas(context=context)
    exec_cmd = "git diff --exit-code backend/infrahub/core/schema/generated"
    with context.cd(ESCAPED_REPO_PATH):
        context.run(exec_cmd)

    # The user-facing schema models live in the Python SDK submodule but are generated here from
    # the same internal definitions. `git diff` from the superproject only tracks the submodule
    # pointer, so the diff must run inside the submodule to see the generated files themselves.
    exec_cmd = "git -C python_sdk diff --exit-code infrahub_sdk/schema/generated"
    with context.cd(ESCAPED_REPO_PATH):
        context.run(exec_cmd)

    _generate_protocols(context=context)
    exec_cmd = "git diff --exit-code backend/infrahub/core/protocols.py backend/tests/protocols.py"
    with context.cd(ESCAPED_REPO_PATH):
        context.run(exec_cmd)

    # The SDK protocols are likewise generated into the submodule from the core models here.
    exec_cmd = "git -C python_sdk diff --exit-code infrahub_sdk/protocols.py"
    with context.cd(ESCAPED_REPO_PATH):
        context.run(exec_cmd)

    _generate_custom_graphql_types(context=context)
    exec_cmd = "git diff --exit-code backend/infrahub/generators/graphql_queries/ backend/infrahub/computed_attribute/graphql_queries/"
    with context.cd(ESCAPED_REPO_PATH):
        context.run(exec_cmd)

    _generate_sdk_error_bindings(context=context)
    _check_sdk_error_bindings_committed(context=context)


ERROR_CATALOGUE_SOURCE = "schema/error-catalogue.json"
SDK_SUBMODULE = "python_sdk"
SDK_EXCEPTIONS_BASE = "infrahub_sdk/exceptions/base.py"
SDK_ERROR_BINDINGS = "infrahub_sdk/exceptions/catalogue.py"


def _run_stdout(context: Context, command: str) -> str:
    """Stdout of a command that must succeed, with the command's own stderr reported when it does not.

    Raises:
        ErrorCatalogueGenerationError: when the command exits non-zero.

    """
    from infrahub.errors.sdk_bindings import ErrorCatalogueGenerationError

    result = context.run(command, hide=True, warn=True)
    if result is None:
        return ""
    if result.exited != 0:
        raise ErrorCatalogueGenerationError(f"`{command}` exited {result.exited}: {result.stderr.strip()}")
    return result.stdout.strip()


def _check_sdk_error_bindings_committed(
    context: Context, repo_base: Path = REPO_BASE, submodule: str = SDK_SUBMODULE, bindings: str = SDK_ERROR_BINDINGS
) -> None:
    """Fail when the generated error bindings are missing from, or stale against, the submodule's HEAD.

    A file absent from HEAD and a committed file gone stale need different fixes, so the two are
    reported separately.

    Raises:
        ErrorCatalogueGenerationError: when the submodule is not checked out.
        Exit: when the bindings are uncommitted or stale, naming the fix for each.

    """
    from infrahub.errors.sdk_bindings import BindingsState, ErrorCatalogueGenerationError, classify_bindings_state

    with context.cd(str(repo_base)):
        # Git's repository discovery walks upwards, so `git -C python_sdk` silently answers for the
        # superproject when the submodule is not checked out. Every answer below would then describe
        # the wrong repository.
        toplevel = _run_stdout(context, f"git -C {submodule} rev-parse --show-toplevel")
        if Path(toplevel).resolve() != (repo_base / submodule).resolve():
            raise ErrorCatalogueGenerationError(
                f"{submodule} is not a checked-out Git repository. "
                f"Run `git submodule update --init {submodule}` and try again."
            )

        # A submodule with no commits yet has no HEAD to ask, which is the same answer as a HEAD that
        # does not carry the file.
        head = context.run(f"git -C {submodule} rev-parse --verify --quiet HEAD", hide=True, warn=True)
        at_head = ""
        if head is not None and head.exited == 0:
            at_head = _run_stdout(context, f"git -C {submodule} ls-tree HEAD -- {bindings}")
        working_tree = _run_stdout(
            context,
            f"git -C {submodule} status --porcelain --untracked-files=all -- {bindings}",
        )
        if at_head and working_tree:
            context.run(f"git -C {submodule} diff -- {bindings}", warn=True)

    state = classify_bindings_state(tracked_at_head=bool(at_head), working_tree_differs=bool(working_tree))
    if state is BindingsState.UP_TO_DATE:
        return

    if state is BindingsState.NOT_COMMITTED:
        message = (
            f"{submodule}/{bindings} is generated but is not committed in the SDK.\n\n"
            "Fix: commit it in the Python SDK repository, then bump the submodule pointer here."
        )
    else:
        message = (
            f"{submodule}/{bindings} is out of date with {ERROR_CATALOGUE_SOURCE}.\n\n"
            "Fix:\n  uv run invoke backend.generate\n\n"
            "Then commit the regenerated file in the Python SDK repository and push again."
        )
    raise Exit(f"\nERROR: {message}\n", code=1)


@task(name="export-error-catalogue")
def export_error_catalogue(context: Context, output: str = "schema/error-catalogue.json") -> None:  # noqa: ARG001
    """Export the Infrahub error catalogue to a JSON Schema artefact."""
    from infrahub.errors.export import write_catalogue

    destination = Path(output)
    if not destination.is_absolute():
        destination = REPO_BASE / destination

    written = write_catalogue(destination)
    print(f" - [{NAMESPACE}] Wrote error catalogue to {written}")


def _generate_sdk_error_bindings(context: Context) -> None:
    """Render the SDK's error catalogue bindings into the submodule."""
    from infrahub.errors.sdk_bindings import load_catalogue, render_bindings, scan_sdk_exceptions

    catalogue = load_catalogue(REPO_BASE / ERROR_CATALOGUE_SOURCE)
    adopted, defined = scan_sdk_exceptions(REPO_BASE / SDK_SUBMODULE / SDK_EXCEPTIONS_BASE)
    rendered = render_bindings(
        catalogue=catalogue, adopted=adopted, defined=defined, template_dir=REPO_BASE / "backend" / "templates"
    )

    output = REPO_BASE / SDK_SUBMODULE / SDK_ERROR_BINDINGS
    output.write_text(rendered, encoding="utf-8")

    execute_command(context=context, command=f'ruff format "{output}"')
    execute_command(context=context, command=f'ruff check --fix "{output}"')


def _generate_schemas(context: Context) -> None:
    from jinja2 import Environment, FileSystemLoader, StrictUndefined

    from infrahub.core.schema.definitions.internal import (
        attribute_schema,
        base_node_schema,
        generic_schema,
        node_schema,
        relationship_schema,
    )

    env = Environment(loader=FileSystemLoader(f"{REPO_BASE}/backend/templates"), undefined=StrictUndefined)
    generated = f"{REPO_BASE}/backend/infrahub/core/schema/generated"
    template = env.get_template("generate_schema.j2")

    attributes_rendered = template.render(schema="AttributeSchema", node=attribute_schema, parent="HashableModel")
    attribute_schema_output = f"{generated}/attribute_schema.py"
    Path(attribute_schema_output).write_text(attributes_rendered, encoding="utf-8")

    base_node_rendered = template.render(schema="BaseNodeSchema", node=base_node_schema, parent="HashableModel")
    base_node_schema_output = f"{generated}/base_node_schema.py"
    Path(base_node_schema_output).write_text(base_node_rendered, encoding="utf-8")

    generic_schema_stripped = generic_schema.without_duplicates(base_node_schema)
    generic_rendered = template.render(schema="GenericSchema", node=generic_schema_stripped, parent="BaseNodeSchema")
    generic_schema_output = f"{generated}/genericnode_schema.py"
    Path(generic_schema_output).write_text(generic_rendered, encoding="utf-8")

    node_schema_stripped = node_schema.without_duplicates(base_node_schema)
    node_rendered = template.render(schema="NodeSchema", node=node_schema_stripped, parent="BaseNodeSchema")
    node_schema_output = f"{generated}/node_schema.py"
    Path(node_schema_output).write_text(node_rendered, encoding="utf-8")

    relationship_rendered = template.render(
        schema="RelationshipSchema", node=relationship_schema, parent="HashableModel"
    )
    relationship_schema_output = f"{generated}/relationship_schema.py"
    Path(relationship_schema_output).write_text(relationship_rendered, encoding="utf-8")

    execute_command(context=context, command=f'ruff format "{generated}"')
    execute_command(context=context, command=f'ruff check --fix "{generated}"')

    _generate_schemas_sdk(context=context)


def _attribute_kinds_by_parameters(expected_parameters: set[str]) -> dict[str, list[str]]:
    """Group attribute kinds by the parameters model the backend selects for each.

    Deriving the grouping from the backend mapping keeps the generated discriminated union in
    step with it; the caller supplies the set of parameters models its variants cover.

    Raises:
        ValueError: If the backend mapping yields a parameters model set that differs from
            ``expected_parameters``, so the variant definitions are updated in lockstep.

    """
    from infrahub.core.schema.attribute_parameters import get_attribute_parameters_class_for_kind
    from infrahub.types import ATTRIBUTE_KIND_LABELS

    groups: dict[str, list[str]] = {}
    for attribute_kind in ATTRIBUTE_KIND_LABELS:
        groups.setdefault(get_attribute_parameters_class_for_kind(attribute_kind).__name__, []).append(attribute_kind)
    if set(groups) != expected_parameters:
        raise ValueError(
            "Attribute parameters mapping changed; update attribute_variant_specs to match: "
            f"{sorted(groups)} != {sorted(expected_parameters)}"
        )
    return groups


def _sdk_extension_field(name: str, annotation: str, default_definition: str, description: str) -> dict[str, str]:
    return {
        "name": name,
        "external_type_annotation": annotation,
        "external_default_definition": default_definition,
        "description": description,
        "external_pattern": "",
        "min": "",
        "max": "",
    }


def _sdk_extension_families(suffix: str) -> list[dict[str, Any]]:
    """Write-only models describing an extension of an existing node.

    Extension nodes are addressed by kind and carry the attributes and relationships to add,
    so they reuse the discriminated attribute union and the relationship model of the variant.
    """
    node_extension_fields = [
        _sdk_extension_field("kind", "str", "...", "Kind of the existing node to extend."),
        _sdk_extension_field(
            "attributes",
            f"list[AttributeSchema{suffix}]",
            "default_factory=list",
            "Attributes to add to the existing node.",
        ),
        _sdk_extension_field(
            "relationships",
            f"list[RelationshipSchema{suffix}]",
            "default_factory=list",
            "Relationships to add to the existing node.",
        ),
    ]
    return [
        {"class_name": f"NodeExtension{suffix}", "parent": "BaseModel", "attributes": node_extension_fields},
        {
            "class_name": f"SchemaExtension{suffix}",
            "parent": "BaseModel",
            "attributes": [
                _sdk_extension_field(
                    "nodes",
                    f"list[NodeExtension{suffix}]",
                    "default_factory=list",
                    "Nodes to extend with additional attributes and relationships.",
                ),
            ],
        },
    ]


def _sdk_root(
    suffix: str,
    with_version: bool,
    model_config_args: str,
    with_extensions: bool,
    with_infrahub_version: bool,
) -> dict[str, Any]:
    config_field = [f"model_config = ConfigDict({model_config_args})"] if model_config_args else []
    # Required on write: the load endpoint rejects a payload without it, so the offline
    # validator must reach the same verdict.
    version_field = ["version: str"] if with_version else []
    # The load endpoint accepts and ignores it, so a schema file written by an export loads unchanged.
    infrahub_version_field = ["infrahub_version: str | None = None"] if with_infrahub_version else []
    extensions_field = [f"extensions: SchemaExtension{suffix} | None = None"] if with_extensions else []
    fields = [
        *config_field,
        *version_field,
        *infrahub_version_field,
        f"nodes: list[NodeSchema{suffix}] = Field(default_factory=list)",
        f"generics: list[GenericSchema{suffix}] = Field(default_factory=list)",
        *extensions_field,
    ]
    return {"class_name": f"InfrahubSchema{suffix}", "fields": fields}


def _sdk_profile_template_families(suffix: str) -> list[dict[str, Any]]:
    """Read-only node families for profiles and templates (no write variant exists).

    Both are a base node plus the list of generics they inherit from, mirroring their internal
    counterparts; only the extra field is declared, the rest comes from the parent.
    """
    from infrahub.core.constants import UpdateSupport, Visibility
    from infrahub.core.schema.definitions.internal import SchemaAttribute

    def inherit_from(subject: str) -> SchemaAttribute:
        return SchemaAttribute(
            name="inherit_from",
            kind="List",
            internal_kind=str,
            default_factory="list",
            description=f"List of Generic Kind that this {subject} is inheriting from",
            optional=True,
            extra={"update": UpdateSupport.ALLOWED, "visibility": Visibility.READ},
        )

    return [
        {
            "class_name": f"ProfileSchema{suffix}",
            "parent": f"BaseNodeSchema{suffix}",
            "attributes": [inherit_from("profile")],
        },
        {
            "class_name": f"TemplateSchema{suffix}",
            "parent": f"BaseNodeSchema{suffix}",
            "attributes": [inherit_from("template")],
        },
    ]


# Values are sourced from ATTRIBUTE_KIND_LABELS to stay in step with the backend; the SDK's
# historical AttributeKind member names (e.g. MAC_ADDRESS) do not follow a single rule, so they
# are mapped explicitly here.
_ATTRIBUTE_KIND_MEMBER_NAMES = {
    "ID": "ID",
    "Dropdown": "DROPDOWN",
    "Text": "TEXT",
    "TextArea": "TEXTAREA",
    "DateTime": "DATETIME",
    "Email": "EMAIL",
    "Password": "PASSWORD",
    "HashedPassword": "HASHEDPASSWORD",
    "URL": "URL",
    "File": "FILE",
    "MacAddress": "MAC_ADDRESS",
    "Color": "COLOR",
    "Number": "NUMBER",
    "NumberPool": "NUMBERPOOL",
    "Bandwidth": "BANDWIDTH",
    "IPHost": "IPHOST",
    "IPNetwork": "IPNETWORK",
    "IPAddress": "IPADDRESS",
    "Boolean": "BOOLEAN",
    "Checkbox": "CHECKBOX",
    "List": "LIST",
    "JSON": "JSON",
    "Any": "ANY",
}


@dataclass(frozen=True)
class SdkEnumSpecs:
    """The (str, Enum) specs and discriminator lookups used to type the constrained SDK fields.

    ``enum_specs`` is the ordered ``name -> [(member, value)]`` mapping (its order sets the class
    order in the generated enums.py); the two ``*_value_to_member`` lookups map enum values back to
    member names for the attribute-kind and computed-attribute-kind discriminated unions.
    """

    enum_specs: dict[str, list[tuple[str, str]]]
    attribute_kind_value_to_member: dict[str, str]
    computed_kind_value_to_member: dict[str, str]


def _sdk_enum_specs() -> SdkEnumSpecs:
    """Build the dedicated (str, Enum) specs used to type the constrained SDK fields."""
    from enum import Enum

    from infrahub.core.constants import (
        AllowOverrideType,
        BranchSupportType,
        ComputedAttributeKind,
        HashableModelState,
        RelationshipCardinality,
        RelationshipDeleteBehavior,
        RelationshipDirection,
        RelationshipKind,
        SchemaAttributeDisplay,
    )
    from infrahub.types import ATTRIBUTE_KIND_LABELS

    def members(enum_cls: type[Enum]) -> list[tuple[str, str]]:
        return [(member.name, member.value) for member in enum_cls]

    attribute_kind_members = [(_ATTRIBUTE_KIND_MEMBER_NAMES[value], value) for value in ATTRIBUTE_KIND_LABELS]
    enum_specs: dict[str, list[tuple[str, str]]] = {
        "BranchSupportType": members(BranchSupportType),
        "RelationshipKind": members(RelationshipKind),
        "RelationshipCardinality": members(RelationshipCardinality),
        "RelationshipDirection": members(RelationshipDirection),
        "RelationshipDeleteBehavior": members(RelationshipDeleteBehavior),
        "AllowOverrideType": members(AllowOverrideType),
        "SchemaState": members(HashableModelState),
        "SchemaAttributeDisplay": members(SchemaAttributeDisplay),
        "ComputedAttributeKind": members(ComputedAttributeKind),
        "AttributeKind": attribute_kind_members,
    }
    return SdkEnumSpecs(
        enum_specs=enum_specs,
        attribute_kind_value_to_member={value: member for member, value in attribute_kind_members},
        computed_kind_value_to_member={value: member for member, value in members(ComputedAttributeKind)},
    )


def _sdk_kind_field(
    description: str, class_name: str, values: list[str], value_to_member: dict[str, str]
) -> dict[str, str]:
    """Render a discriminated-union ``kind`` field as a Literal of enum members.

    A Literal of enum members keeps the discriminator tied to the shared enum while still
    validating correctly under ``use_enum_values=True``.
    """
    members = ", ".join(f"{class_name}.{value_to_member[value]}" for value in values)
    return {
        "name": "kind",
        "external_type_annotation": f"Literal[{members}]",
        "external_default_definition": "...",
        "description": description,
        "external_pattern": "",
        "min": "",
        "max": "",
    }


def _write_sdk_generated_init(generated: str) -> None:
    init_content = (
        '# Generated by "invoke backend.generate", do not edit directly\n'
        "from . import contract, enums, read, write\n\n"
        '__all__ = ["contract", "enums", "read", "write"]\n'
    )
    Path(f"{generated}/__init__.py").write_text(init_content, encoding="utf-8")


# Top-level keys `GET /api/schema` returns that have no counterpart on the write root. They are
# read-only rather than unknown, so a raw response body resubmitted to the load endpoint warns
# instead of failing. Pinned against the API response model by a backend test.
_ROOT_READ_ONLY_FIELDS = frozenset({"main", "namespaces", "profiles", "templates"})


def _family_field_name(attribute: "SchemaAttribute | dict[str, str]") -> str:
    """Name of a family field, declared either as a SchemaAttribute or as a pre-rendered dict."""
    return attribute["name"] if isinstance(attribute, dict) else attribute.name


def _render_field_table(fields_by_class: dict[str, frozenset[str]]) -> str:
    entries = ""
    for class_name, fields in sorted(fields_by_class.items()):
        names = ", ".join(f'"{name}"' for name in sorted(fields))
        entries += f'    "{class_name}": frozenset({{{names}}}),\n'
    return entries


def _write_sdk_generated_contract(
    generated: str,
    read_only_fields: dict[str, frozenset[str]],
    keep_in_export_fields: dict[str, frozenset[str]],
) -> None:
    content = (
        '# Generated by "invoke backend.generate", do not edit directly\n'
        '"""Field tables of the write contract, keyed by generated write class name.\n'
        "\n"
        "`READ_ONLY_FIELDS` lists the fields the contract knows at that location but the user may not\n"
        "set: a field the read API returns, the bookkeeping a schema dumped from the internal models\n"
        "carries, or a field belonging to a sibling variant of a discriminated union. Submitting one\n"
        "is reported as a warning and the value is dropped, where an extra field that is not listed\n"
        "is an error.\n"
        "\n"
        "`KEEP_IN_EXPORT_FIELDS` lists the optional fields a schema export keeps unless they hold\n"
        "their default.\n"
        "\n"
        "Each entry already includes what the class inherits, so a lookup is by class name alone.\n"
        '"""\n'
        "\n"
        "READ_ONLY_FIELDS: dict[str, frozenset[str]] = {\n"
        f"{_render_field_table(read_only_fields)}"
        "}\n"
        "\n"
        "# Optional fields a schema export keeps unless they hold their default, keyed the same way: a\n"
        "# shortened export without them fails validation.\n"
        "KEEP_IN_EXPORT_FIELDS: dict[str, frozenset[str]] = {\n"
        f"{_render_field_table(keep_in_export_fields)}"
        "}\n"
    )
    Path(f"{generated}/contract.py").write_text(content, encoding="utf-8")


@dataclass(frozen=True)
class SdkVariant:
    """One generated module of the SDK schema family (``write.py`` / ``read.py``)."""

    name: str
    """Name of the generated module, without the ``.py`` extension."""

    suffix: str
    """Suffix appended to every class name generated for this variant."""

    minimum: "Visibility"
    """Lowest field visibility a definition needs to appear in this variant."""

    model_config_args: str
    """Arguments rendered into the ``ConfigDict`` of every generated model."""

    with_version: bool
    """Whether the root model requires the ``version`` field."""

    with_extensions: bool
    """Whether the root model carries the schema-extension field."""

    with_infrahub_version: bool
    """Whether the root model accepts the optional ``infrahub_version`` field."""

    with_computed_field: bool
    """Whether the module imports pydantic's ``computed_field`` to serialize ``kind``."""

    extra_families: "Callable[[str], list[dict[str, Any]]]"
    """Builder, keyed on the suffix, for the model families unique to this variant."""


class SdkSchemaGenerator:
    """Render the user-facing write/read schema models into the Python SDK.

    Both variants are produced from the same ``internal.py`` definitions by filtering each
    field on its ``visibility`` classification (write ⊆ read ⊆ internal), except ``state`` on
    a dropdown choice, which only the write variant declares. The output is
    self-contained (only pydantic + typing) so it imports with just the SDK installed.

    The definitions, the jinja environment and the field building blocks shared by every
    render are held as attributes. The backend and jinja2 imports stay inside the methods
    that need them: ``tasks/backend.py`` must import without the backend installed.
    """

    def __init__(self, context: Context) -> None:
        from jinja2 import Environment, FileSystemLoader, StrictUndefined

        from infrahub.core.constants import (
            DEFAULT_KIND_MAX_LENGTH,
            DEFAULT_KIND_MIN_LENGTH,
            NAME_REGEX,
            NAMESPACE_REGEX,
            NODE_NAME_REGEX,
            ComputedAttributeKind,
            HashableModelState,
            UpdateSupport,
            Visibility,
        )
        from infrahub.core.schema.definitions.internal import (
            SchemaAttribute,
            attribute_schema,
            base_node_schema,
            generic_schema,
            node_schema,
            relationship_schema,
        )

        self.context = context

        env = Environment(loader=FileSystemLoader(f"{REPO_BASE}/backend/templates"), undefined=StrictUndefined)
        self.template = env.get_template("generate_schema_sdk.j2")
        self.enums_template = env.get_template("generate_schema_sdk_enums.j2")
        self.generated = f"{REPO_BASE}/python_sdk/infrahub_sdk/schema/generated"

        self.enums = _sdk_enum_specs()

        self.attribute_schema = attribute_schema
        self.base_node_schema = base_node_schema
        self.relationship_schema = relationship_schema
        self.node_stripped = node_schema.without_duplicates(base_node_schema)
        self.generic_stripped = generic_schema.without_duplicates(base_node_schema)

        self.write_extra = {"update": UpdateSupport.ALLOWED, "visibility": Visibility.WRITE}

        # The attribute sub-blocks (choices, parameters, computed_attribute) are value models of
        # their own. They are emitted as dedicated data models so the write contract is explicit
        # rather than an opaque mapping. The attribute itself is a discriminated union on its kind:
        # each variant narrows kind to the kinds sharing one parameters shape and carries that
        # parameters model, so a given kind only validates against its own parameters.
        # computed_attribute discriminates on its own kind field.
        self.dropdown_choice_fields = [
            self._field("name", "Text", "Name of the choice, must be unique within the dropdown."),
            self._field("description", "Text", "Description of the choice.", optional=True),
            self._field(
                "color",
                "Text",
                "Color of the choice, must be a valid HTML color code.",
                optional=True,
                regex=r"#[0-9a-fA-F]{6}\b",
            ),
            self._field("label", "Text", "Human friendly representation of the choice.", optional=True),
        ]
        self.section_schema_fields = [
            self._field(
                "name",
                "Text",
                "Name of the section, must be unique within the node. "
                "'details' and names that start with 'builtin_' are reserved.",
                regex=NAME_REGEX,
                min_length=DEFAULT_KIND_MIN_LENGTH,
                max_length=DEFAULT_KIND_MAX_LENGTH,
            ),
            self._field("label", "Text", "Title of the section."),
            self._field("description", "Text", "Description shown under the title of the section.", optional=True),
            self._field(
                "order_weight",
                "Number",
                "Position of the section among the sections of the node, lowest first. "
                "A weight below 1 places the section before Details.",
                optional=True,
            ),
            self._field(
                "collapsible",
                "Boolean",
                "Whether the section can be collapsed on the detail page.",
                optional=True,
                default_value=True,
            ),
            self._field(
                "collapsed",
                "Boolean",
                "Whether the section starts collapsed on the detail page. Requires collapsible.",
                optional=True,
                default_value=False,
            ),
            SchemaAttribute(
                name="state",
                kind="Text",
                internal_kind=HashableModelState,
                description="Expected state of the section after loading the schema",
                default_value=HashableModelState.PRESENT,
                enum=HashableModelState.available_types(),
                enum_class="SchemaState",
                optional=True,
                extra={"update": UpdateSupport.NOT_APPLICABLE, "visibility": Visibility.WRITE},
            ),
            SchemaAttribute(
                name="inherited",
                kind="Boolean",
                description="Internal value to indicate if the section was inherited from a Generic node.",
                default_value=False,
                optional=True,
                extra={"update": UpdateSupport.NOT_APPLICABLE, "visibility": Visibility.READ},
            ),
            SchemaAttribute(
                name="builtin",
                kind="Boolean",
                description="Internal value to indicate if Infrahub provides the section, such as Details.",
                default_value=False,
                optional=True,
                extra={"update": UpdateSupport.NOT_APPLICABLE, "visibility": Visibility.READ},
            ),
        ]
        # `state: absent` is how a schema file removes a choice, while the read API leaves `state` out
        # of choices like the other nested bookkeeping fields, so only the write variant declares it.
        attribute_state = next(attribute for attribute in attribute_schema.attributes if attribute.name == "state")
        self.dropdown_choice_write_fields = [
            attribute_state.model_copy(update={"description": "Expected state of the choice after loading the schema"})
        ]

        self.kind_migrate_entry_fields = [
            self._field(
                "name",
                "Text",
                "Previous name of the node or generic; defaults to the current name when not set.",
                optional=True,
                regex=NODE_NAME_REGEX,
            ),
            self._field(
                "namespace",
                "Text",
                "Previous namespace of the node or generic; defaults to the current namespace when not set.",
                optional=True,
                regex=NAMESPACE_REGEX,
            ),
        ]
        self.element_migrate_entry_fields = [
            self._field("name", "Text", "Previous name of the attribute or relationship.", regex=NAME_REGEX),
        ]

        self.list_parameters_fields = [
            self._field(
                "regex", "Text", "Regular expression that each list item value must match if defined", optional=True
            ),
        ]
        self.text_parameters_fields = [
            self._field(
                "regex", "Text", "Regular expression that attribute value must match if defined", optional=True
            ),
            self._field("min_length", "Number", "Set a minimum number of characters allowed.", optional=True),
            self._field("max_length", "Number", "Set a maximum number of characters allowed.", optional=True),
        ]
        self.number_parameters_fields = [
            self._field("min_value", "Number", "Set a minimum value allowed.", optional=True),
            self._field("max_value", "Number", "Set a maximum value allowed.", optional=True),
            self._field(
                "excluded_values",
                "Text",
                "List of values or range of values not allowed for the attribute, format is: '100,150-200,280,300-400'",
                optional=True,
                regex=r"^(\d+(?:-\d+)?)(?:,\d+(?:-\d+)?)*$",
            ),
        ]
        self.number_pool_range_fields = [
            self._field("start", "Number", "First number of the range, 1 when unset", optional=True),
            self._field(
                "end", "Number", "Last number of the range, the largest supported number when unset", optional=True
            ),
            self._field("weight", "Number", "Ranges with a higher weight are allocated from first", optional=True),
        ]
        # An unset range list declares one range open at both ends, and an empty one declares no range.
        ranges_field = _sdk_extension_field(
            "ranges",
            "list[NumberPoolRange__VARIANT__] | None",
            "default=None",
            "Ranges the NumberPool allocates from, without overlap. "
            "Unset means one range with no start or end; an empty list means no range",
        )
        self.number_pool_parameters_fields = [
            self._field(
                "end_range",
                "Number",
                "Deprecated, use ranges instead. End of the single range, "
                "defaults to the largest supported number when only start_range is set",
                optional=True,
            ),
            self._field(
                "start_range",
                "Number",
                "Deprecated, use ranges instead. Start of the single range, defaults to 1 when only end_range is set",
                optional=True,
            ),
            ranges_field,
            # Only the schema synchronizer assigns the pool, so a schema load ignores a submitted id.
            SchemaAttribute(
                name="number_pool_id",
                kind="Text",
                description="The ID of the numberpool associated with this attribute. "
                "Only set after the number pool has been provisioned.",
                optional=True,
                extra={"update": UpdateSupport.NOT_SUPPORTED, "visibility": Visibility.READ},
            ),
            self._field(
                "allocation_scope",
                "List",
                "Fields of the kind that divide the pool's space; "
                "allocation returns the lowest free number within the writer's division",
                optional=True,
                internal_kind=list[str],
            ),
        ]

        self.computed_kind_description = "Defines how the value of the attribute is computed."
        self.computed_user_fields = [
            self._computed_kind_field(ComputedAttributeKind.USER.value),
        ]
        self.computed_jinja2_fields = [
            self._computed_kind_field(ComputedAttributeKind.JINJA2.value),
            self._field(
                "jinja2_template", "Text", "Jinja2 template used to compute the value, required when kind is Jinja2."
            ),
        ]
        self.computed_transform_fields = [
            self._computed_kind_field(ComputedAttributeKind.TRANSFORM_PYTHON.value),
            self._field("transform", "Text", "Python transform name or ID, required when kind is TransformPython."),
        ]

        # The attribute is modelled as a discriminated union on kind. Each variant narrows kind to
        # the set of kinds the backend maps to one parameters shape, and carries that parameters
        # model. The kind -> parameters split is derived from the backend mapping so the union stays
        # in step with it; the generic variant absorbs every kind not claimed by a specific one.
        # Order sets the union member order. Second element is the backend parameters class name
        # (SDK class = name + suffix).
        self.attribute_variant_specs: list[tuple[str, str]] = [
            ("TextAttribute", "TextAttributeParameters"),
            ("NumberAttribute", "NumberAttributeParameters"),
            ("ListAttribute", "ListAttributeParameters"),
            ("NumberPoolAttribute", "NumberPoolParameters"),
            ("GenericAttribute", "AttributeParameters"),
        ]
        self.kinds_by_parameters = _attribute_kinds_by_parameters(
            {parameters for _, parameters in self.attribute_variant_specs}
        )

        self.kind_description = next(attr for attr in attribute_schema.attributes if attr.name == "kind").description
        self.parameters_source = next(attr for attr in attribute_schema.attributes if attr.name == "parameters")

    def generate(self) -> None:
        """Render every variant, the shared enums module and the package ``__init__``."""
        Path(self.generated).mkdir(parents=True, exist_ok=True)

        enum_names = self._render_enums()

        for variant in self._variants():
            rendered = self.template.render(
                pre_families=self._pre_families(variant.minimum, variant.suffix),
                aliases=self._aliases(variant.suffix),
                families=self._families(variant.minimum, variant.suffix) + variant.extra_families(variant.suffix),
                model_config_args=variant.model_config_args,
                root=_sdk_root(
                    variant.suffix,
                    variant.with_version,
                    variant.model_config_args,
                    with_extensions=variant.with_extensions,
                    with_infrahub_version=variant.with_infrahub_version,
                ),
                enum_names=enum_names,
                with_computed_field=variant.with_computed_field,
            )
            rendered = rendered.replace("__VARIANT__", variant.suffix)
            Path(f"{self.generated}/{variant.name}.py").write_text(rendered, encoding="utf-8")

        _write_sdk_generated_contract(
            self.generated,
            read_only_fields=self._read_only_fields(),
            keep_in_export_fields=self._keep_in_export_fields(),
        )
        _write_sdk_generated_init(self.generated)

        execute_command(context=self.context, command=f'ruff format "{self.generated}"')
        execute_command(context=self.context, command=f'ruff check --fix "{self.generated}"')

    @staticmethod
    def _variants() -> list[SdkVariant]:
        from infrahub.core.constants import Visibility

        # use_enum_values keeps runtime field values as plain strings even though fields are typed
        # with the dedicated enums, so equality against strings and serialization stay unchanged.
        model_config_args = 'extra="ignore", use_enum_values=True'

        # Each variant carries an extra-families builder for the models unique to it: the write
        # variant adds the extension models, the read variant adds the profile/template projections.
        # Both variants expose ``kind`` as a property, but only the read variant serializes it (via
        # ``@computed_field``), so only the read variant imports ``computed_field``.
        return [
            SdkVariant(
                name="write",
                suffix="Write",
                minimum=Visibility.WRITE,
                model_config_args=model_config_args,
                with_version=True,
                with_extensions=True,
                with_infrahub_version=True,
                with_computed_field=False,
                extra_families=_sdk_extension_families,
            ),
            SdkVariant(
                name="read",
                suffix="Read",
                minimum=Visibility.READ,
                model_config_args=model_config_args,
                with_version=False,
                with_extensions=False,
                with_infrahub_version=False,
                with_computed_field=True,
                extra_families=_sdk_profile_template_families,
            ),
        ]

    def _render_enums(self) -> list[str]:
        """Render the self-contained enums module and return the sorted enum class names."""
        enums_rendered = self.enums_template.render(
            enums=[
                {"name": name, "members": [(member, repr(value)) for member, value in members]}
                for name, members in self.enums.enum_specs.items()
            ]
        )
        Path(f"{self.generated}/enums.py").write_text(enums_rendered, encoding="utf-8")
        return sorted(self.enums.enum_specs)

    def _field(
        self,
        name: str,
        kind: str,
        description: str,
        *,
        optional: bool = False,
        regex: str | None = None,
        min_length: int | None = None,
        max_length: int | None = None,
        enum: list[str] | None = None,
        default_value: int | None = None,
        internal_kind: "type[Any] | GenericAlias | None" = None,
    ) -> "SchemaAttribute":
        from infrahub.core.schema.definitions.internal import SchemaAttribute

        return SchemaAttribute(
            name=name,
            kind=kind,
            description=description,
            extra=self.write_extra,
            optional=optional,
            regex=regex,
            min_length=min_length,
            max_length=max_length,
            enum=enum,
            default_value=default_value,
            internal_kind=internal_kind,
        )

    def _computed_kind_field(self, value: str) -> dict[str, str]:
        return _sdk_kind_field(
            self.computed_kind_description,
            "ComputedAttributeKind",
            [value],
            self.enums.computed_kind_value_to_member,
        )

    @staticmethod
    def _visible(node: "SchemaNode", minimum: "Visibility") -> list[Any]:
        return [attribute for attribute in node.attributes if attribute.visibility >= minimum]

    def _parameters_field(self, parameters_name: str) -> dict[str, str]:
        return {
            "name": "parameters",
            "external_type_annotation": f"{parameters_name}__VARIANT__ | None",
            "external_default_definition": self.parameters_source.external_default_definition,
            "description": self.parameters_source.description,
            "external_pattern": self.parameters_source.external_pattern,
            "min": self.parameters_source.min,
            "max": self.parameters_source.max,
        }

    def _attribute_variant_families(self, minimum: "Visibility", suffix: str) -> list[dict[str, Any]]:
        base_name = f"AttributeSchemaBase{suffix}"
        base_fields = [
            attribute for attribute in self._visible(self.attribute_schema, minimum) if attribute.name != "parameters"
        ]
        families: list[dict[str, Any]] = [{"class_name": base_name, "parent": "BaseModel", "attributes": base_fields}]
        for variant, parameters_name in self.attribute_variant_specs:
            kind_field = _sdk_kind_field(
                self.kind_description,
                "AttributeKind",
                self.kinds_by_parameters[parameters_name],
                self.enums.attribute_kind_value_to_member,
            )
            families.append(
                {
                    "class_name": f"{variant}{suffix}",
                    "parent": base_name,
                    "attributes": [kind_field, self._parameters_field(parameters_name)],
                }
            )
        return families

    def _pre_families(self, minimum: "Visibility", suffix: str) -> list[dict[str, Any]]:
        from infrahub.core.constants import Visibility
        from infrahub.core.schema.definitions.internal import SchemaAttribute

        base = f"AttributeParameters{suffix}"
        return [
            {"class_name": base, "parent": "BaseModel", "attributes": []},
            {
                "class_name": f"ListAttributeParameters{suffix}",
                "parent": base,
                "attributes": self.list_parameters_fields,
            },
            {
                "class_name": f"TextAttributeParameters{suffix}",
                "parent": base,
                "attributes": self.text_parameters_fields,
            },
            {
                "class_name": f"NumberAttributeParameters{suffix}",
                "parent": base,
                "attributes": self.number_parameters_fields,
            },
            {
                "class_name": f"NumberPoolRange{suffix}",
                "parent": "BaseModel",
                "attributes": self.number_pool_range_fields,
            },
            {
                "class_name": f"NumberPoolParameters{suffix}",
                "parent": base,
                "attributes": [
                    attribute
                    for attribute in self.number_pool_parameters_fields
                    if not isinstance(attribute, SchemaAttribute) or attribute.visibility >= minimum
                ],
            },
            {
                "class_name": f"DropdownChoice{suffix}",
                "parent": "BaseModel",
                "attributes": self.dropdown_choice_fields
                + (self.dropdown_choice_write_fields if minimum is Visibility.WRITE else []),
            },
            {
                "class_name": f"KindMigrateEntry{suffix}",
                "parent": "BaseModel",
                "attributes": self.kind_migrate_entry_fields,
            },
            {
                "class_name": f"ElementMigrateEntry{suffix}",
                "parent": "BaseModel",
                "attributes": self.element_migrate_entry_fields,
            },
            {
                "class_name": f"SectionSchema{suffix}",
                "parent": "BaseModel",
                "attributes": [
                    attribute for attribute in self.section_schema_fields if attribute.visibility >= minimum
                ],
            },
            {
                "class_name": f"ComputedAttributeUser{suffix}",
                "parent": "BaseModel",
                "attributes": self.computed_user_fields,
            },
            {
                "class_name": f"ComputedAttributeJinja2{suffix}",
                "parent": "BaseModel",
                "attributes": self.computed_jinja2_fields,
            },
            {
                "class_name": f"ComputedAttributeTransformPython{suffix}",
                "parent": "BaseModel",
                "attributes": self.computed_transform_fields,
            },
            *self._attribute_variant_families(minimum, suffix),
        ]

    def _aliases(self, suffix: str) -> list[str]:
        variant_members = "".join(f"        {variant}{suffix},\n" for variant, _ in self.attribute_variant_specs)
        return [
            (
                f"ComputedAttribute{suffix} = Annotated[\n"
                f"    Union[\n"
                f"        ComputedAttributeUser{suffix},\n"
                f"        ComputedAttributeJinja2{suffix},\n"
                f"        ComputedAttributeTransformPython{suffix},\n"
                f"    ],\n"
                f'    Field(discriminator="kind"),\n'
                "]"
            ),
            (
                f"AttributeSchema{suffix} = Annotated[\n"
                f"    Union[\n"
                f"{variant_members}"
                f"    ],\n"
                f'    Field(discriminator="kind"),\n'
                "]"
            ),
        ]

    def _families(self, minimum: "Visibility", suffix: str) -> list[dict[str, Any]]:
        return [
            {
                "class_name": f"RelationshipSchema{suffix}",
                "parent": "BaseModel",
                "attributes": self._visible(self.relationship_schema, minimum),
            },
            self._base_node_family(minimum, suffix),
            {
                "class_name": f"NodeSchema{suffix}",
                "parent": f"BaseNodeSchema{suffix}",
                "attributes": self._visible(self.node_stripped, minimum),
            },
            {
                "class_name": f"GenericSchema{suffix}",
                "parent": f"BaseNodeSchema{suffix}",
                "attributes": self._visible(self.generic_stripped, minimum),
            },
        ]

    def _families_for_contract(self, minimum: "Visibility") -> list[dict[str, Any]]:
        """Every generated write family, at the given field visibility."""
        suffix = "Write"
        return self._pre_families(minimum, suffix) + self._families(minimum, suffix) + _sdk_extension_families(suffix)

    @staticmethod
    def _declared_names(families: list[dict[str, Any]]) -> dict[str, set[str]]:
        """Field names each family declares itself, excluding what it inherits."""
        names: dict[str, set[str]] = {}
        for family in families:
            fields = {_family_field_name(attribute) for attribute in family["attributes"]}
            # A computed field is part of the payload only for the variant that serializes it.
            fields |= {computed["name"] for computed in family.get("computed_fields", []) if computed["serialize"]}
            names[family["class_name"]] = fields
        return names

    @staticmethod
    def _inherited_names(families: list[dict[str, Any]], declared: dict[str, set[str]]) -> dict[str, set[str]]:
        """Field names each family accepts, following its parent chain."""
        parents = {family["class_name"]: family["parent"] for family in families}
        resolved: dict[str, set[str]] = {}
        for class_name in declared:
            names: set[str] = set()
            current: str | None = class_name
            while current in declared:
                names |= declared[current]
                current = parents.get(current)
            resolved[class_name] = names
        return resolved

    def _value_model_read_only_fields(self, write_names: dict[str, set[str]]) -> dict[str, set[str]]:
        """Non-settable fields of the value models, taken from their internal counterparts.

        The parameters, choice, migrate entry, computed-attribute and extension models are declared in this
        generator rather than derived from internal.py, so they omit the bookkeeping fields every
        internal schema model carries (``id``, ``state``; a choice declares ``state``, which removes
        it when set to absent) and each computed-attribute variant omits
        the fields of its siblings. All of those names appear in a schema dumped from the internal
        models, so they are tolerated with a warning rather than reported as unknown.
        """
        from infrahub.core.schema import NodeExtensionSchema, SchemaExtension
        from infrahub.core.schema import attribute_parameters as parameters_module
        from infrahub.core.schema.computed_attribute import ComputedAttribute
        from infrahub.core.schema.dropdown import DropdownChoice
        from infrahub.core.schema.migrate_entry import ElementMigrateEntry, KindMigrateEntry
        from infrahub.core.schema.section import SectionSchema

        suffix = "Write"
        internal_counterparts: dict[str, Any] = {
            f"DropdownChoice{suffix}": DropdownChoice,
            f"SectionSchema{suffix}": SectionSchema,
            f"KindMigrateEntry{suffix}": KindMigrateEntry,
            f"ElementMigrateEntry{suffix}": ElementMigrateEntry,
            f"NumberPoolRange{suffix}": parameters_module.NumberPoolRangeParameters,
            f"SchemaExtension{suffix}": SchemaExtension,
            f"NodeExtension{suffix}": NodeExtensionSchema,
        }
        for variant in ("User", "Jinja2", "TransformPython"):
            internal_counterparts[f"ComputedAttribute{variant}{suffix}"] = ComputedAttribute
        for _, parameters_name in self.attribute_variant_specs:
            internal_counterparts[f"{parameters_name}{suffix}"] = getattr(parameters_module, parameters_name)

        return {
            class_name: set(internal.model_fields) - write_names.get(class_name, set())
            for class_name, internal in internal_counterparts.items()
        }

    def _read_only_fields(self) -> dict[str, frozenset[str]]:
        """Field names a generated write class does not accept but a submitted schema may carry.

        Two sources feed the table: a field the read variant of a class declares and the write
        variant does not, and a field the internal counterpart of a value model declares and the
        generated write model does not. Deriving both here rather than reading the emitted modules
        keeps the table in step with the definitions the models themselves come from.

        Each entry is resolved through the parent chain, so a consumer looks a class up by name and
        needs to know nothing about how the generated models inherit from each other.
        """
        from infrahub.core.constants import Visibility

        write_families = self._families_for_contract(Visibility.WRITE)
        write_declared = self._declared_names(write_families)
        read_declared = self._declared_names(self._families_for_contract(Visibility.READ))

        # An entry is kept for every class, including the empty ones, so resolving through the
        # parent chain does not stop at a class that declares no read-only field of its own.
        declared = {
            class_name: fields - write_declared.get(class_name, set()) for class_name, fields in read_declared.items()
        }
        for class_name, fields in self._value_model_read_only_fields(
            write_names=self._inherited_names(families=write_families, declared=write_declared)
        ).items():
            declared[class_name] = declared.get(class_name, set()) | fields

        read_only = self._inherited_names(families=write_families, declared=declared)
        read_only["InfrahubSchemaWrite"] = set(_ROOT_READ_ONLY_FIELDS)

        return {class_name: frozenset(fields) for class_name, fields in read_only.items() if fields}

    def _keep_in_export_fields(self) -> dict[str, frozenset[str]]:
        """Field names a schema export removes from a generated write class only when they hold their default value.

        Each entry is resolved through the parent chain, as the read-only table is.
        """
        from infrahub.core.constants import Visibility
        from infrahub.core.schema.definitions.internal import SchemaAttribute

        write_families = self._families_for_contract(Visibility.WRITE)
        declared = {
            family["class_name"]: {
                attribute.name
                for attribute in family["attributes"]
                if isinstance(attribute, SchemaAttribute) and attribute.keep_in_export
            }
            for family in write_families
        }
        kept = self._inherited_names(families=write_families, declared=declared)
        return {class_name: frozenset(fields) for class_name, fields in kept.items() if fields}

    def _base_node_family(self, minimum: "Visibility", suffix: str) -> dict[str, Any]:
        """Base node family shared by node/generic/profile/template.

        Every node model exposes the derived ``kind`` (from namespace+name) on both write and read so
        attribute access works when reading a locally-authored schema. It only *serializes* on read:
        on write it is a plain property, so ``kind`` never round-trips into the write payload. The read
        variant additionally carries the server-computed ``hash`` field. All propagate to
        node/generic/profile/template via this base.
        """
        from infrahub.core.constants import UpdateSupport, Visibility
        from infrahub.core.schema.definitions.internal import SchemaAttribute

        attributes = [attribute for attribute in self.base_node_schema.attributes if attribute.visibility >= minimum]
        family: dict[str, Any] = {
            "class_name": f"BaseNodeSchema{suffix}",
            "parent": "BaseModel",
            "attributes": attributes,
            "computed_fields": [
                {
                    "name": "kind",
                    "return_type": "str",
                    "expression": 'f"{self.namespace}{self.name}"',
                    "serialize": minimum == Visibility.READ,
                }
            ],
        }
        if minimum == Visibility.READ:
            # `hash` is computed by the server and only exposed on read.
            hash_field = SchemaAttribute(
                name="hash",
                kind="Text",
                internal_kind=str,
                description="Hash of the node computed by the server.",
                optional=True,
                extra={"update": UpdateSupport.NOT_SUPPORTED, "visibility": Visibility.READ},
            )
            family["attributes"] = [*attributes, hash_field]
        return family


def _generate_schemas_sdk(context: Context) -> None:
    """Render the user-facing write/read schema models into the Python SDK."""
    SdkSchemaGenerator(context=context).generate()


def _jinja2_filter_inheritance(value: dict[str, Any], sync: bool = False) -> str:
    inherit_from: list[str] = value.get("inherit_from", [])

    suffix = "Sync" if sync else ""

    if not inherit_from:
        return f"CoreNode{suffix}"
    return ", ".join([f"{item}{suffix}" for item in inherit_from])


def _jinja2_filter_render_attribute(value: dict[str, Any], use_python_primitive: bool = False) -> str:
    from infrahub.types import ATTRIBUTE_TYPES

    attr_name: str = value["name"]
    attr_kind: str = value["kind"]
    optional: bool = value.get("optional", False)

    if "enum" in value and not use_python_primitive:
        return f"{attr_name}: Enum"

    if use_python_primitive:
        value = PYTHON_PRIMITIVE_MAP[attr_kind.lower()]
        if optional:
            value = f"Optional[{value}]"
        return f"{attr_name}: {value}"

    value = ATTRIBUTE_TYPES[attr_kind].infrahub
    if optional:
        value = f"{value}Optional"
    return f"{attr_name}: {value}"


def _jinja2_filter_render_relationship(value: dict[str, Any]) -> str:
    peer = value.get("peer", "")
    name = value["name"]
    if peer:
        return f"{name}: RelationshipManager[{peer}]"
    return f"{name}: RelationshipManager"


def _sort_and_filter_models(
    models: list[dict[str, Any]], filters: list[tuple[str, str]] | None = None
) -> list[dict[str, Any]]:
    if filters is None:
        filters = [("Core", "Node")]

    filtered: list[dict[str, Any]] = []

    for model in models:
        if (model["namespace"], model["name"]) in filters:
            continue
        filtered.append(model)

    return sorted(filtered, key=lambda k: (k["namespace"].lower(), k["name"].lower()))


def _generate_protocols(context: Context) -> None:
    import sys

    from jinja2 import Environment, FileSystemLoader, StrictUndefined

    from infrahub.core.schema.definitions.core import core_models

    # We need to insert this folder in the search order to ensure
    # that it appears before the python_sdk folder since that folder also has
    # a 'tests' module and the sys.path seems to be random between runs.
    sys.path.insert(0, f"{REPO_BASE}/backend")
    from tests.helpers.schema import test_models

    env = Environment(loader=FileSystemLoader(f"{REPO_BASE}/backend/templates"), undefined=StrictUndefined)
    env.filters["inheritance"] = _jinja2_filter_inheritance
    env.filters["render_attribute"] = _jinja2_filter_render_attribute
    env.filters["render_relationship"] = _jinja2_filter_render_relationship

    # Export protocols for backend code use
    generated = f"{REPO_BASE}/backend/infrahub/core"
    template = env.get_template("generate_protocols.j2")

    protocols_rendered = template.render(
        generics=_sort_and_filter_models(core_models["generics"]), models=_sort_and_filter_models(core_models["nodes"])
    )
    protocols_output = f"{generated}/protocols.py"
    Path(protocols_output).write_text(protocols_rendered, encoding="utf-8")

    execute_command(context=context, command=f"ruff format {protocols_output}")
    execute_command(context=context, command=f"ruff check --fix {protocols_output}")

    # Export test protocols for backend code use
    generated = f"{REPO_BASE}/backend/tests/"

    test_models["nodes"].extend(core_models["nodes"])
    test_models["generics"].extend(core_models["generics"])
    protocols_rendered = template.render(
        generics=_sort_and_filter_models(test_models["generics"]), models=_sort_and_filter_models(test_models["nodes"])
    )
    protocols_output = f"{generated}/protocols.py"
    Path(protocols_output).write_text(protocols_rendered, encoding="utf-8")

    execute_command(context=context, command=f"ruff format {protocols_output}")
    execute_command(context=context, command=f"ruff check --fix {protocols_output}")

    # Export protocols for Python SDK code use
    protocols_output = f"{REPO_BASE}/python_sdk/infrahub_sdk/protocols.py"
    Path(protocols_output).write_text(_render_sdk_protocols(), encoding="utf-8")

    execute_command(context=context, command=f"ruff format {protocols_output}")
    execute_command(context=context, command=f"ruff check --fix {protocols_output}")


def _render_sdk_protocols() -> str:
    """Render the protocols the SDK ships, using the SDK's own generator."""
    from typing import assert_never

    from infrahub_sdk.protocols_generator.generator import CodeGenerator
    from infrahub_sdk.protocols_generator.target import ProtocolTarget
    from infrahub_sdk.schema import (
        GenericSchemaAPI,
        MainSchemaTypesAll,
        NodeSchemaAPI,
        ProfileSchemaAPI,
        TemplateSchemaAPI,
    )

    from infrahub import config
    from infrahub.core.schema import (
        GenericSchema,
        NodeSchema,
        ProfileSchema,
        SchemaRoot,
        TemplateSchema,
        core_models,
        internal_schema,
    )
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.schema.read_schema import build_read_schema

    # Processing a schema branch reads the settings, so they have to be loaded even though
    # generation never reaches a database.
    config.load_and_exit()

    schema_branch = SchemaBranch(cache={}, name="default")
    schema_branch.load_schema(schema=SchemaRoot(**internal_schema).merge(schema=SchemaRoot(**core_models)))
    schema_branch.process()

    schema: dict[str, MainSchemaTypesAll] = {}
    for kind, node in schema_branch.get_all(include_internal=False).items():
        match node:
            case ProfileSchema():
                schema[kind] = build_read_schema(model=ProfileSchemaAPI, schema=node)
            case TemplateSchema():
                schema[kind] = build_read_schema(model=TemplateSchemaAPI, schema=node)
            case GenericSchema():
                schema[kind] = build_read_schema(model=GenericSchemaAPI, schema=node)
            case NodeSchema():
                schema[kind] = build_read_schema(model=NodeSchemaAPI, schema=node)
            case _:
                assert_never(node)

    return CodeGenerator(schema=schema, target=ProtocolTarget.SDK_CORE).render()
