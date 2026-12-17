from __future__ import annotations

import ast
import inspect
import textwrap
from typing import TypeGuard

from infrahub.trigger.tasks import trigger_configure_all

READS_UNDER_FAMILY_LOCKS = {
    "TemplateFingerprintCollector",
    "gather_trigger_display_labels_jinja2",
    "gather_trigger_hfid",
    "gather_all_automations",
}


def _called_name(node: ast.Call) -> str | None:
    match node.func:
        case ast.Name(id=name):
            return name
        case ast.Attribute(attr=name):
            return name
    return None


def _calls(nodes: list[ast.AST]) -> set[str]:
    return {
        name
        for root in nodes
        for node in ast.walk(root)
        if isinstance(node, ast.Call) and (name := _called_name(node)) is not None
    }


def _holds_family_locks(node: ast.AST) -> TypeGuard[ast.AsyncWith]:
    return isinstance(node, ast.AsyncWith) and any(
        isinstance(item.context_expr, ast.Call) and _called_name(item.context_expr) == "template_fingerprint_locks"
        for item in node.items
    )


def _calls_outside_locks(node: ast.AST) -> set[str]:
    if _holds_family_locks(node):
        return set()
    own = {name} if isinstance(node, ast.Call) and (name := _called_name(node)) is not None else set()
    return own.union(*(_calls_outside_locks(child) for child in ast.iter_child_nodes(node)))


def test_configure_all_reads_template_triggers_under_family_locks() -> None:
    """A display label or HFID setup for a newer schema must not write between the read and the forced update."""
    tree = ast.parse(textwrap.dedent(inspect.getsource(trigger_configure_all.fn)))
    locked_blocks = [node for node in ast.walk(tree) if _holds_family_locks(node)]

    assert len(locked_blocks) == 1
    assert _calls(list(locked_blocks[0].body)) & READS_UNDER_FAMILY_LOCKS == READS_UNDER_FAMILY_LOCKS
    assert _calls_outside_locks(tree) & READS_UNDER_FAMILY_LOCKS == set()
