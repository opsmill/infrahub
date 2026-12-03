from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import pytest

from infrahub import config
from infrahub.core.constants import RepositoryOperationalStatus
from infrahub.core.initialization import create_branch
from infrahub.log import PREFECT_RUN_LOGGERS
from tests.helpers.git import LocalRemote
from tests.helpers.repository_sync import FLOW_RUN_LOGGER, create_repository_node, run_add_flow, run_sync_flow
from tests.helpers.test_app import TestInfrahubApp

if TYPE_CHECKING:
    from pathlib import Path

    from infrahub_sdk import InfrahubClient

    from infrahub.core.node import Node
    from infrahub.database import InfrahubDatabase

TRUNK = "main"
SCHEMA_CONFIG = "schemas:\n  - schema.yml\n"


def widget_schema(name_attribute: str) -> str:
    return (
        'version: "1.0"\n'
        "nodes:\n"
        "  - name: Widget\n"
        "    namespace: Testing\n"
        "    attributes:\n"
        "      - name: name\n"
        "        kind: Text\n"
        f"{name_attribute}"
    )


def import_run_warnings(caplog: pytest.LogCaptureFixture, branch_name: str) -> list[str]:
    """Return the warning-level entries the import of the branch wrote to its task log, in order."""
    return [
        record.getMessage()
        for record in caplog.records
        if record.name == FLOW_RUN_LOGGER
        and record.levelno == logging.WARNING
        and vars(record).get("flow_run_name") == f"Import objects into branch {branch_name}"
    ]


class TestImportSchemaWarnings(TestInfrahubApp):
    """The sync of a repository writes the warnings of its schema load to the task log of the import."""

    @pytest.fixture(autouse=True)
    def no_import_sync_filter(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Every remote branch is a candidate for import, whatever the environment configures."""
        monkeypatch.setattr(config.SETTINGS.git, "import_sync_branch_names", [])

    @pytest.fixture(autouse=True)
    def capture_run_logs(self, caplog: pytest.LogCaptureFixture) -> None:
        for logger_name in PREFECT_RUN_LOGGERS:
            caplog.set_level(logging.INFO, logger=logger_name)

    async def _connect(
        self, db: InfrahubDatabase, tmp_path: Path, name: str, branch_name: str
    ) -> tuple[LocalRemote, Node]:
        remote = LocalRemote.create(directory=tmp_path / name, trunk=TRUNK, branches=[])
        node = await create_repository_node(
            db=db,
            name=name,
            location=str(remote.directory),
            default_branch=TRUNK,
            operational_status=RepositoryOperationalStatus.ONLINE.value,
        )
        state = await run_add_flow(node=node, name=name, location=str(remote.directory))
        assert state.is_completed()
        await create_branch(branch_name=branch_name, db=db, sync_with_git=True)
        return remote, node

    async def _sync(self, client: InfrahubClient, remote: LocalRemote, node: Node, name: str) -> None:
        state = await run_sync_flow(client=client, repository_id=node.id, name=name, location=str(remote.directory))
        assert state.is_completed()

    async def test_a_null_branch_is_logged_as_an_ignored_value(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        initialize_registry: None,
        caplog: pytest.LogCaptureFixture,
        tmp_path: Path,
        git_repos_dir: Path,
    ) -> None:
        name = "null-branch-repo"
        branch_name = "null-branch"
        remote, node = await self._connect(db=db, tmp_path=tmp_path, name=name, branch_name=branch_name)
        remote.commit(
            branch_name=branch_name,
            files={".infrahub.yml": SCHEMA_CONFIG, "schema.yml": widget_schema("        branch: null\n")},
        )
        caplog.clear()

        await self._sync(client=client, remote=remote, node=node, name=name)

        assert import_run_warnings(caplog, branch_name) == [
            "schema load: ''branch' cannot be cleared with null, the submitted value is ignored' (TestingWidget.name)"
        ]

    async def test_a_read_only_field_is_logged_once(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        initialize_registry: None,
        caplog: pytest.LogCaptureFixture,
        tmp_path: Path,
        git_repos_dir: Path,
    ) -> None:
        name = "read-only-field-repo"
        branch_name = "read-only-field"
        remote, node = await self._connect(db=db, tmp_path=tmp_path, name=name, branch_name=branch_name)
        remote.commit(
            branch_name=branch_name,
            files={".infrahub.yml": SCHEMA_CONFIG, "schema.yml": widget_schema("        inherited: false\n")},
        )
        caplog.clear()

        await self._sync(client=client, remote=remote, node=node, name=name)

        assert import_run_warnings(caplog, branch_name) == [
            "schema.yml: nodes[0].attributes[0].inherited: Read-only field, the submitted value is ignored "
            "(received: False)"
        ]

    async def test_a_removed_regex_key_is_logged_as_a_kept_value(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        initialize_registry: None,
        caplog: pytest.LogCaptureFixture,
        tmp_path: Path,
        git_repos_dir: Path,
    ) -> None:
        name = "removed-regex-repo"
        branch_name = "removed-regex"
        remote, node = await self._connect(db=db, tmp_path=tmp_path, name=name, branch_name=branch_name)
        remote.commit(
            branch_name=branch_name,
            files={
                ".infrahub.yml": SCHEMA_CONFIG,
                "schema.yml": widget_schema("        parameters:\n          regex: '^[a-z]+$'\n"),
            },
        )
        await self._sync(client=client, remote=remote, node=node, name=name)
        remote.commit(branch_name=branch_name, files={"schema.yml": widget_schema("")})
        caplog.clear()

        await self._sync(client=client, remote=remote, node=node, name=name)

        assert import_run_warnings(caplog, branch_name) == [
            "schema load: ''parameters.regex' is not in the file and keeps its stored value, "
            "set it to null to remove it' (TestingWidget.name)"
        ]

    async def test_an_empty_parameters_key_keeps_the_regex(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        initialize_registry: None,
        caplog: pytest.LogCaptureFixture,
        tmp_path: Path,
        git_repos_dir: Path,
    ) -> None:
        name = "empty-parameters-repo"
        branch_name = "empty-parameters"
        remote, node = await self._connect(db=db, tmp_path=tmp_path, name=name, branch_name=branch_name)
        remote.commit(
            branch_name=branch_name,
            files={
                ".infrahub.yml": SCHEMA_CONFIG,
                "schema.yml": widget_schema("        parameters:\n          regex: '^[a-z]+$'\n"),
            },
        )
        await self._sync(client=client, remote=remote, node=node, name=name)
        remote.commit(branch_name=branch_name, files={"schema.yml": widget_schema("        parameters:\n")})
        caplog.clear()

        await self._sync(client=client, remote=remote, node=node, name=name)

        widget = await client.schema.get(kind="TestingWidget", branch=branch_name, refresh=True)
        assert widget.get_attribute(name="name").parameters["regex"] == "^[a-z]+$"
        assert import_run_warnings(caplog, branch_name) == [
            "schema load: ''parameters.regex' is not in the file and keeps its stored value, "
            "set it to null to remove it' (TestingWidget.name)"
        ]
