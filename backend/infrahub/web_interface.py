from __future__ import annotations

from typing import TYPE_CHECKING

from fastapi import Request, Response  # noqa: TC002  # FastAPI reads the annotations of the route at runtime
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from infrahub.http_caching import ASK_BEFORE_REUSE, HashedStaticFiles

if TYPE_CHECKING:
    from pathlib import Path

    from fastapi import FastAPI


def add_web_interface(app: FastAPI, build_directory: Path) -> None:
    """Serve a build of the web interface, whose page is the response to every path that no earlier route handles."""
    assets_directory = build_directory / "assets"
    if assets_directory.is_dir():
        app.mount("/assets", HashedStaticFiles(directory=assets_directory), "assets")

    favicons_directory = build_directory / "favicons"
    if favicons_directory.is_dir():
        app.mount("/favicons", StaticFiles(directory=favicons_directory), "favicons")

    templates = Jinja2Templates(directory=build_directory)

    @app.get("/{rest_of_path:path}", include_in_schema=False)
    async def react_app(req: Request, rest_of_path: str) -> Response:  # noqa: ARG001
        # The page names the hashed files, so a browser that reuses it after an upgrade requests files that no longer exist.
        return templates.TemplateResponse(request=req, name="index.html", headers={"Cache-Control": ASK_BEFORE_REUSE})
