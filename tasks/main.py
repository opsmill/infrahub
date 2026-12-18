from invoke import Context, task

from .shared import execute_command
from .utils import ESCAPED_REPO_PATH

NAMESPACE = "MAIN"

# ----------------------------------------------------------------------------
# Formatting tasks
# ----------------------------------------------------------------------------


def _format_ruff(context: Context) -> None:
    """Run ruff to format all Python files."""
    print(f" - [{NAMESPACE}] Format code with ruff")
    exec_cmd = "uv run ruff format . && "
    exec_cmd += "uv run ruff check --fix ."
    with context.cd(ESCAPED_REPO_PATH):
        context.run(exec_cmd)


@task(name="format", default=True)
def format_all(context: Context) -> None:
    """Format the project's Python files with Ruff."""
    _format_ruff(context)

    print(f" - [{NAMESPACE}] All formatters have been executed!")


def _lint_ruff(context: Context) -> None:
    """Run ruff to check that Python files adhere to standards and are formatted."""
    print(f" - [{NAMESPACE}] Check code with ruff")
    exec_cmd = "uv run ruff check . && "
    exec_cmd += "uv run ruff format --check --diff ."

    with context.cd(ESCAPED_REPO_PATH):
        context.run(exec_cmd)


@task
def lint(context: Context) -> None:
    """Check the project's Python files with Ruff."""
    _lint_ruff(context)

    print(f" - [{NAMESPACE}] All linters have been executed!")


@task(name="scan")
def scan(context: Context) -> None:
    """Scan the repository for prohibited keywords."""
    with context.cd(ESCAPED_REPO_PATH):
        base_cmd = "python utilities/scan.py"
        execute_command(context=context, command=base_cmd)
