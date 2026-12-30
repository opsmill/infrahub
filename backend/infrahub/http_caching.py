from __future__ import annotations

from typing import TYPE_CHECKING

from fastapi.staticfiles import StaticFiles

if TYPE_CHECKING:
    import os

    from starlette.responses import Response
    from starlette.types import Scope

ONE_YEAR_IN_SECONDS = 365 * 24 * 60 * 60

REUSE_FOR_ONE_YEAR = f"public, max-age={ONE_YEAR_IN_SECONDS}, immutable"
"""For a file whose name changes when its content changes."""

DO_NOT_KEEP = "no-store"
"""For a response that must always come from the server: a browser can reuse a no-cache response without asking when the user goes back."""

ASK_BEFORE_PRIVATE_REUSE = "private, no-cache"
"""For a response that can require authentication, so that no shared cache keeps it."""


class HashedStaticFiles(StaticFiles):
    """Serve files whose names contain a hash of their content, which a browser can reuse without asking again."""

    def file_response(
        self, full_path: str | os.PathLike[str], stat_result: os.stat_result, scope: Scope, status_code: int = 200
    ) -> Response:
        response = super().file_response(
            full_path=full_path, stat_result=stat_result, scope=scope, status_code=status_code
        )
        response.headers["Cache-Control"] = REUSE_FOR_ONE_YEAR
        return response


def matches_entity_tag(if_none_match: str | None, entity_tag: str) -> bool:
    """Match an existing representation against a wildcard or a list of weak or strong entity tags."""
    if if_none_match is None:
        return False
    if if_none_match.strip() == "*":
        return True
    known_tags = {tag.strip().removeprefix("W/") for tag in if_none_match.split(",")}
    return entity_tag.removeprefix("W/") in known_tags
