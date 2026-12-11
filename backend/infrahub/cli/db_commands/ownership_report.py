from __future__ import annotations

from typing import TYPE_CHECKING

from rich.console import Console

from infrahub.core.initialization import get_root_node
from infrahub.core.migrations.graph.m085_prepare_owners_and_sources import Migration085
from infrahub.core.ownership.report import build_ownership_report

if TYPE_CHECKING:
    from infrahub.database import InfrahubDatabase


def _print_section(console: Console, title: str, count: int, lines: list[str]) -> None:
    for line in ["", f"{title}: {count}", *(f"  {line}" for line in lines)]:
        console.print(line, markup=False, highlight=False, soft_wrap=True)


async def ownership_report(db: InfrahubDatabase) -> None:
    """Print the data whose meaning changes with node owners. The database is not changed."""
    report = await build_ownership_report(db=db)
    console = Console()
    if (await get_root_node(db=db)).graph_version >= Migration085.init().number:
        console.print(
            "The upgrade already ran on this database. It closed the owner edges from attributes to repositories and"
            " from links, so the first section and the section on links list none of them.",
            markup=False,
            highlight=False,
            soft_wrap=True,
        )
    _print_section(
        console,
        title="Attributes that a repository owns (the upgrade removes these owners)",
        count=sum(row.nb_attributes for row in report.repository_owners),
        lines=[
            f"{row.node_kind}.{row.attribute_name}, repository {row.repository_id} ({row.repository_kind}),"
            f" branch {row.branch}: {row.nb_attributes}"
            for row in report.repository_owners
        ],
    )
    _print_section(
        console,
        title=(
            "Attributes that a node other than an account, an account group or a repository owns"
            " (the upgrade keeps these owners)"
        ),
        count=sum(row.nb_attributes for row in report.other_owners),
        lines=[
            f"{row.owner_kind} owns {row.node_kind}.{row.attribute_name}, branch {row.branch}: {row.nb_attributes}"
            for row in report.other_owners
        ],
    )
    _print_section(
        console,
        title="Relationships whose links have owners (the upgrade removes these owners)",
        count=len({row.identifier for row in report.link_owners}),
        lines=[
            f"{row.identifier} ({', '.join(row.peer_kinds)}), owner kind {row.owner_kind},"
            f" branch {row.branch}: {row.nb_links}"
            for row in report.link_owners
        ],
    )
    _print_section(
        console,
        title="Attributes with values that have is_protected set (is_protected is deprecated)",
        count=sum(row.nb_values for row in report.protected_values),
        lines=[
            f"{row.node_kind}.{row.attribute_name}, branch {row.branch}: {row.nb_values}"
            for row in report.protected_values
        ],
    )
