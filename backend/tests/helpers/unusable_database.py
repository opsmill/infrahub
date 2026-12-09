from __future__ import annotations

from infrahub.database import InfrahubDatabase


class UnusableDatabase(InfrahubDatabase):
    """A database with no driver, for code that must not use the database: any use raises `AttributeError`."""

    def __init__(self) -> None:
        pass
