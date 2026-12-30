from __future__ import annotations

import re
from http import HTTPStatus
from pathlib import PurePath
from typing import TYPE_CHECKING

from fastapi.staticfiles import StaticFiles

if TYPE_CHECKING:
    import os

    from starlette.responses import Response
    from starlette.types import Scope

ONE_YEAR_IN_SECONDS = 365 * 24 * 60 * 60

REUSE_FOR_ONE_YEAR = f"public, max-age={ONE_YEAR_IN_SECONDS}, immutable"
"""For a file whose name changes when its content changes."""

ASK_BEFORE_REUSE = "no-cache"
"""For a file that keeps its name when its content changes."""

DO_NOT_KEEP = "no-store"
"""For a response that must always come from the server: a browser can reuse a no-cache response without asking when the user goes back."""

ASK_BEFORE_PRIVATE_REUSE = "private, no-cache"
"""For a response that can require authentication, so that no shared cache keeps it."""


CONTENT_HASH_IN_FILE_NAME = re.compile(r"-(?=[a-z_-]*[A-Z0-9])[A-Za-z0-9_-]{8}\.\w+$")
"""The end of a name such as index-PUVkmycS.js, with a capital letter or a digit so that user-settings.js does not match."""


class AssetStaticFiles(StaticFiles):
    """Serve the files of a build, and let a browser reuse a file without asking only if its name contains a hash of its content."""

    def file_response(
        self, full_path: str | os.PathLike[str], stat_result: os.stat_result, scope: Scope, status_code: int = 200
    ) -> Response:
        response = super().file_response(
            full_path=full_path, stat_result=stat_result, scope=scope, status_code=status_code
        )
        has_content_hash = CONTENT_HASH_IN_FILE_NAME.search(PurePath(full_path).name) is not None
        response.headers["Cache-Control"] = REUSE_FOR_ONE_YEAR if has_content_hash else ASK_BEFORE_REUSE
        if response.status_code == HTTPStatus.NOT_MODIFIED:
            # The gzip middleware skips empty bodies, but a 304 must carry the same Vary fields as the 200.
            response.headers["Vary"] = "Accept-Encoding"
        return response


def matches_entity_tag(if_none_match: str | None, entity_tag: str) -> bool:
    """Match an existing representation against a wildcard or a list of weak or strong entity tags."""
    if if_none_match is None:
        return False
    if if_none_match.strip() == "*":
        return True
    known_tags = {tag.strip().removeprefix("W/") for tag in if_none_match.split(",")}
    return entity_tag.removeprefix("W/") in known_tags
