from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from infrahub_sdk.protocols import CoreCheckDefinition, CoreGraphQLQuery, CoreStandardGroup

from infrahub.checks.models import CheckDefinitionRunSource, RequestCheckDefinitionRun
from infrahub.core.constants import InfrahubKind
from infrahub.core.initialization import create_branch
from infrahub.core.node import Node
from infrahub.core.registry import registry
from infrahub.events.repository_action import CommitUpdatedEvent
from infrahub.git.import_errors import RepositoryImportError
from infrahub.workers.dependencies import build_event_service
from infrahub.workflows.catalogue import REQUEST_CHECK_DEFINITION_RUN
from tests.adapters.event import MemoryInfrahubEvent
from tests.adapters.workflow import WorkflowRecorder
from tests.helpers.dependency_override import override_dependency
from tests.helpers.workflow_override import override_workflow
from tests.integration.git.fingerprint_base import FingerprintImportTestBase

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from fast_depends.dependencies import Provider
    from infrahub_sdk import InfrahubClient

    from infrahub.context import InfrahubContext
    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase
    from infrahub.events.models import EventContext
    from infrahub.workflows.constants import WorkflowPriority
    from infrahub.workflows.models import WorkflowDefinition, WorkflowInfo
    from tests.helpers.file_repo import FileRepo

GLOBAL_CHECK = "car_description_check"
TARGETED_CHECK = "owner_age_check"
ADDED_CHECK = "added_check"
TAKEN_CHECK = "taken_check"
FLOW_RUN_LOGGER = "prefect.flow_runs"
FINGERPRINT_ATTRIBUTES = ("fingerprint", "dependencies", "dependencies_complete")


@dataclass(frozen=True)
class StoredEditCase:
    name: str
    check_name: str
    edit: Callable[[CoreCheckDefinition, dict[str, str]], None]
    expected_reasons: str


def _set_attribute(attribute: str, value: Any) -> Callable[[CoreCheckDefinition, dict[str, str]], None]:
    def edit(check_definition: CoreCheckDefinition, peers: dict[str, str]) -> None:
        getattr(check_definition, attribute).value = value

    return edit


def _point_query_at_other_query(check_definition: CoreCheckDefinition, peers: dict[str, str]) -> None:
    check_definition.query = peers["other_query"]


def _target_people_group(check_definition: CoreCheckDefinition, peers: dict[str, str]) -> None:
    check_definition.targets = peers["people_group"]


STORED_EDIT_CASES = [
    StoredEditCase(
        name="query",
        check_name=GLOBAL_CHECK,
        edit=_point_query_at_other_query,
        expected_reasons="definition changed",
    ),
    StoredEditCase(
        name="file_path",
        check_name=GLOBAL_CHECK,
        edit=_set_attribute("file_path", "checks/moved.py"),
        expected_reasons="definition changed",
    ),
    StoredEditCase(
        name="class_name",
        check_name=GLOBAL_CHECK,
        edit=_set_attribute("class_name", "RenamedCheck"),
        expected_reasons="definition changed",
    ),
    StoredEditCase(
        name="parameters",
        check_name=TARGETED_CHECK,
        edit=_set_attribute("parameters", {"owner": "age__value"}),
        expected_reasons="definition changed",
    ),
    StoredEditCase(
        name="timeout",
        check_name=GLOBAL_CHECK,
        edit=_set_attribute("timeout", 44),
        expected_reasons="definition changed",
    ),
    StoredEditCase(
        name="targets",
        check_name=GLOBAL_CHECK,
        edit=_target_people_group,
        expected_reasons="definition changed",
    ),
    StoredEditCase(
        name="dependencies",
        check_name=GLOBAL_CHECK,
        edit=_set_attribute("dependencies", ["checks/removed.py"]),
        expected_reasons="dependency files changed",
    ),
    StoredEditCase(
        name="dependencies_complete",
        check_name=GLOBAL_CHECK,
        edit=_set_attribute("dependencies_complete", False),
        expected_reasons="dependency files changed",
    ),
    StoredEditCase(
        name="fingerprint",
        check_name=GLOBAL_CHECK,
        edit=_set_attribute("fingerprint", "0" * 64),
        expected_reasons="fingerprint changed",
    ),
    StoredEditCase(
        name="no_fingerprint_before_the_import",
        check_name=GLOBAL_CHECK,
        edit=_set_attribute("fingerprint", None),
        expected_reasons="first fingerprint",
    ),
]


class CheckRunRefusingWorkflow(WorkflowRecorder):
    """Records each submission, and raises on the submission of a check definition run before recording it."""

    async def submit_workflow(
        self,
        workflow: WorkflowDefinition,
        context: InfrahubContext | EventContext | None = None,
        parameters: dict[str, Any] | None = None,
        tags: list[str] | None = None,
        priority: WorkflowPriority | None = None,
    ) -> WorkflowInfo:
        if workflow == REQUEST_CHECK_DEFINITION_RUN:
            raise RuntimeError("workflow server unreachable")
        return await super().submit_workflow(
            workflow=workflow, context=context, parameters=parameters, tags=tags, priority=priority
        )


def _started_runs(recorder: WorkflowRecorder) -> list[RequestCheckDefinitionRun]:
    return [call["parameters"]["model"] for call in recorder.get_submit_calls_for(REQUEST_CHECK_DEFINITION_RUN)]


def _import_run(check_definition_id: str, repository_id: str, commit: str) -> RequestCheckDefinitionRun:
    return RequestCheckDefinitionRun(
        branch="main",
        check_definition_id=check_definition_id,
        repository_id=repository_id,
        source=CheckDefinitionRunSource.IMPORT,
        commit=commit,
    )


def _started_run_log_lines(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [
        record.getMessage()
        for record in caplog.records
        if record.getMessage().startswith("Started a run of every member of the check definition")
    ]


def _remove_fingerprint_attributes_from_branch_schema(branch: Branch) -> None:
    """Give the branch the core schema from before the check instance kind and the check fingerprint attributes."""
    schema_branch = registry.schema.get_schema_branch(name=branch.name).duplicate()
    schema_branch.delete(name=InfrahubKind.CHECKINSTANCE)
    check_definition = schema_branch.get_node(name=InfrahubKind.CHECKDEFINITION)
    check_definition.relationships = [
        relationship for relationship in check_definition.relationships if relationship.name != "instances"
    ]
    check_definition.attributes = [
        attribute for attribute in check_definition.attributes if attribute.name not in FINGERPRINT_ATTRIBUTES
    ]
    schema_branch.set(name=InfrahubKind.CHECKDEFINITION, schema=check_definition)
    task_target = schema_branch.get_generic(name=InfrahubKind.TASKTARGET)
    task_target.used_by = [kind for kind in task_target.used_by if kind != InfrahubKind.CHECKINSTANCE]
    schema_branch.set(name=InfrahubKind.TASKTARGET, schema=task_target)
    schema_branch.process()
    registry.schema.set_schema_branch(name=branch.name, schema=schema_branch)
    branch.update_schema_hash()


class TestFingerprintCheckDefinition(FingerprintImportTestBase):
    @pytest.fixture
    def workflow_recorder(self, repository_id: str, dependency_provider: Provider) -> Iterator[WorkflowRecorder]:
        # Installed after the repository fixture, so the first import runs on the live workflow backend.
        with override_workflow(WorkflowRecorder(), dependency_provider=dependency_provider) as recorder:
            yield recorder

    @pytest.fixture(autouse=True)
    def capture_import_log(self, caplog: pytest.LogCaptureFixture) -> Iterator[None]:
        with caplog.at_level(logging.INFO, logger=FLOW_RUN_LOGGER):
            yield

    async def _import_on_branch(self, client: InfrahubClient, repository_id: str, branch_name: str) -> None:
        repo = await self._initialized_repo(client=client, repository_id=repository_id)
        commit = repo.get_commit_value(branch_name="main")
        await repo.import_objects_from_files(infrahub_branch_name=branch_name, commit=commit)

    async def test_import_stores_fingerprint_and_dependencies(self, repository_id: str, client: InfrahubClient) -> None:
        check_definitions = {
            check_definition.name.value: check_definition
            for check_definition in await client.all(kind=CoreCheckDefinition)
        }

        assert sorted(check_definitions) == [GLOBAL_CHECK, TARGETED_CHECK]
        assert check_definitions[GLOBAL_CHECK].dependencies.value == ["checks/car_overview.py"]
        assert check_definitions[TARGETED_CHECK].dependencies.value == ["checks/car_owner_age.py"]
        for check_definition in check_definitions.values():
            assert check_definition.dependencies_complete.value is True
            assert len(check_definition.fingerprint.value or "") == 64

    async def test_reimport_without_change_starts_nothing(
        self, repository_id: str, client: InfrahubClient, workflow_recorder: WorkflowRecorder
    ) -> None:
        before = (await client.get(kind=CoreCheckDefinition, name__value=GLOBAL_CHECK)).fingerprint.value

        await self._reimport_current_commit(client=client, repository_id=repository_id)

        assert _started_runs(workflow_recorder) == []
        assert (await client.get(kind=CoreCheckDefinition, name__value=GLOBAL_CHECK)).fingerprint.value == before

    async def test_created_definition_runs_every_member(
        self,
        repository_id: str,
        client: InfrahubClient,
        workflow_recorder: WorkflowRecorder,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        await (await client.get(kind=CoreCheckDefinition, name__value=GLOBAL_CHECK)).delete()

        commit = await self._reimport_current_commit(client=client, repository_id=repository_id)

        created = await client.get(kind=CoreCheckDefinition, name__value=GLOBAL_CHECK)
        assert _started_runs(workflow_recorder) == [
            _import_run(check_definition_id=created.id, repository_id=repository_id, commit=commit)
        ]
        assert _started_run_log_lines(caplog) == [
            f"Started a run of every member of the check definition '{GLOBAL_CHECK}': created"
        ]

    @pytest.mark.parametrize("case", STORED_EDIT_CASES, ids=[case.name for case in STORED_EDIT_CASES])
    async def test_changed_input_runs_every_member(
        self,
        case: StoredEditCase,
        repository_id: str,
        client: InfrahubClient,
        workflow_recorder: WorkflowRecorder,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        peers = {
            "other_query": (await client.get(kind=CoreGraphQLQuery, name__value="cartags")).id,
            "people_group": (await client.get(kind=CoreStandardGroup, name__value="people")).id,
        }
        check_definition = await client.get(kind=CoreCheckDefinition, name__value=case.check_name)
        case.edit(check_definition, peers)
        await check_definition.save()

        commit = await self._reimport_current_commit(client=client, repository_id=repository_id)

        assert _started_runs(workflow_recorder) == [
            _import_run(check_definition_id=check_definition.id, repository_id=repository_id, commit=commit)
        ]
        assert _started_run_log_lines(caplog) == [
            f"Started a run of every member of the check definition '{case.check_name}': {case.expected_reasons}"
        ]

    async def test_import_on_another_branch_stores_and_starts_nothing(
        self,
        db: InfrahubDatabase,
        repository_id: str,
        client: InfrahubClient,
        workflow_recorder: WorkflowRecorder,
    ) -> None:
        on_main = await client.get(kind=CoreCheckDefinition, name__value=GLOBAL_CHECK)
        await create_branch(branch_name="check-import-branch", db=db)
        on_branch = await client.get(kind=CoreCheckDefinition, name__value=GLOBAL_CHECK, branch="check-import-branch")
        on_branch.fingerprint.value = None
        on_branch.dependencies.value = None
        await on_branch.save()

        await self._import_on_branch(client=client, repository_id=repository_id, branch_name="check-import-branch")

        imported = await client.get(kind=CoreCheckDefinition, name__value=GLOBAL_CHECK, branch="check-import-branch")
        assert imported.fingerprint.value == on_main.fingerprint.value
        assert imported.dependencies.value == ["checks/car_overview.py"]
        assert imported.dependencies_complete.value is True
        assert _started_runs(workflow_recorder) == []

    async def test_import_on_branch_that_is_not_rebased_leaves_fingerprints_out(
        self,
        db: InfrahubDatabase,
        repository_id: str,
        client: InfrahubClient,
        workflow_recorder: WorkflowRecorder,
    ) -> None:
        branch = await create_branch(branch_name="check-not-rebased", db=db)
        _remove_fingerprint_attributes_from_branch_schema(branch=branch)
        await branch.save(db=db)
        on_branch = await client.get(kind=CoreCheckDefinition, name__value=GLOBAL_CHECK, branch=branch.name)
        on_branch.timeout.value = 44
        await on_branch.save()

        await self._import_on_branch(client=client, repository_id=repository_id, branch_name=branch.name)

        imported = await client.get(kind=CoreCheckDefinition, name__value=GLOBAL_CHECK, branch=branch.name)
        assert imported.timeout.value == 60
        assert not any(hasattr(imported, attribute) for attribute in FINGERPRINT_ATTRIBUTES)
        assert _started_runs(workflow_recorder) == []

    async def test_new_commit_without_watch_changes_every_fingerprint(
        self,
        repository_id: str,
        client: InfrahubClient,
        file_repo: FileRepo,
        workflow_recorder: WorkflowRecorder,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        check_definitions = {
            check_definition.name.value: check_definition
            for check_definition in await client.all(kind=CoreCheckDefinition)
        }
        check_file = Path(file_repo.path) / "checks/car_overview.py"

        new_commit = await self._commit_edit_and_reimport(
            client=client,
            repository_id=repository_id,
            file_repo=file_repo,
            edits={"checks/car_overview.py": check_file.read_text(encoding="utf-8") + "\n# edited\n"},
        )

        assert [run.commit for run in _started_runs(workflow_recorder)] == [new_commit, new_commit]
        assert sorted(_started_runs(workflow_recorder), key=lambda run: run.check_definition_id) == sorted(
            [
                _import_run(check_definition_id=check_definition.id, repository_id=repository_id, commit=new_commit)
                for check_definition in check_definitions.values()
            ],
            key=lambda run: run.check_definition_id,
        )
        assert sorted(_started_run_log_lines(caplog)) == [
            f"Started a run of every member of the check definition '{GLOBAL_CHECK}': fingerprint changed",
            f"Started a run of every member of the check definition '{TARGETED_CHECK}': fingerprint changed",
        ]

    async def test_failure_to_start_the_runs_leaves_the_import_complete(
        self,
        repository_id: str,
        client: InfrahubClient,
        file_repo: FileRepo,
        dependency_provider: Provider,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Every object of the import is already saved, so the import still completes and announces its commit."""
        workflow = CheckRunRefusingWorkflow()
        events = MemoryInfrahubEvent()
        check_file = Path(file_repo.path) / "checks/car_overview.py"

        with (
            override_workflow(workflow, dependency_provider=dependency_provider),
            override_dependency(build_event_service, lambda: events, dependency_provider=dependency_provider),
        ):
            new_commit = await self._commit_edit_and_reimport(
                client=client,
                repository_id=repository_id,
                file_repo=file_repo,
                edits={"checks/car_overview.py": check_file.read_text(encoding="utf-8") + "\n# not submitted\n"},
            )

        assert [event.commit for event in events.events if isinstance(event, CommitUpdatedEvent)] == [new_commit]
        assert _started_runs(workflow) == []
        assert [
            (record.getMessage(), record.exc_info[0] if record.exc_info else None)
            for record in caplog.records
            if record.getMessage().startswith("Failed to start the runs")
        ] == [
            (
                "Failed to start the runs of the check definitions changed by the import of branch 'main'",
                RuntimeError,
            )
        ]

    async def test_failure_after_the_check_definitions_still_runs_the_changed_ones(
        self,
        repository_id: str,
        client: InfrahubClient,
        file_repo: FileRepo,
        workflow_recorder: WorkflowRecorder,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """The changed fingerprints are already saved, so their runs would otherwise never start."""
        check_definitions = await client.all(kind=CoreCheckDefinition)
        config_file = Path(file_repo.path) / ".infrahub.yml"
        broken_config = config_file.read_text(encoding="utf-8").replace(
            'targets: "people"\n    transformation: "person_with_cars"\n',
            'targets: "missing-group"\n    transformation: "person_with_cars"\n',
            1,
        )
        check_file = Path(file_repo.path) / "checks/car_overview.py"

        with pytest.raises(
            RepositoryImportError,
            match=r"^Artifact definition 'Ownership report': Unable to find the node missing-group / CoreGroup in the database\.$",
        ):
            await self._commit_edit_and_reimport(
                client=client,
                repository_id=repository_id,
                file_repo=file_repo,
                edits={
                    ".infrahub.yml": broken_config,
                    "checks/car_overview.py": check_file.read_text(encoding="utf-8") + "\n# edited again\n",
                },
            )

        new_commit = file_repo.repo.head.commit.hexsha
        assert sorted(_started_runs(workflow_recorder), key=lambda run: run.check_definition_id) == sorted(
            [
                _import_run(check_definition_id=check_definition.id, repository_id=repository_id, commit=new_commit)
                for check_definition in check_definitions
            ],
            key=lambda run: run.check_definition_id,
        )
        assert sorted(_started_run_log_lines(caplog)) == [
            f"Started a run of every member of the check definition '{GLOBAL_CHECK}': fingerprint changed",
            f"Started a run of every member of the check definition '{TARGETED_CHECK}': fingerprint changed",
        ]

    async def test_failure_partway_through_the_check_definitions_still_runs_the_saved_ones(
        self,
        db: InfrahubDatabase,
        repository_id: str,
        client: InfrahubClient,
        file_repo: FileRepo,
        workflow_recorder: WorkflowRecorder,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """A check definition saved before the failure already has its fingerprint, so its run would otherwise never start."""
        other_repository = await Node.init(schema=InfrahubKind.REPOSITORY, db=db)
        await other_repository.new(db=db, name="other-checks", location="https://git.example.com/other-checks.git")
        await other_repository.save(db=db)
        query = await client.get(kind=CoreGraphQLQuery, name__value="cartags")
        taken = await Node.init(schema=InfrahubKind.CHECKDEFINITION, db=db)
        await taken.new(
            db=db,
            name=TAKEN_CHECK,
            repository=other_repository,
            query=query.id,
            file_path="checks/other.py",
            class_name="Check",
        )
        await taken.save(db=db)
        config_file = Path(file_repo.path) / ".infrahub.yml"
        new_definitions = "".join(
            f'  - name: "{name}"\n    file_path: "checks/car_overview.py"\n    class_name: "CarDescription"\n'
            for name in (ADDED_CHECK, TAKEN_CHECK)
        )
        config = config_file.read_text(encoding="utf-8").replace(
            "check_definitions:\n", f"check_definitions:\n{new_definitions}", 1
        )

        with pytest.raises(
            RepositoryImportError,
            match=rf"^Check definition '{TAKEN_CHECK}' \(checks/car_overview\.py\): Violates uniqueness constraint 'name'$",
        ):
            await self._commit_edit_and_reimport(
                client=client, repository_id=repository_id, file_repo=file_repo, edits={".infrahub.yml": config}
            )

        added = await client.get(kind=CoreCheckDefinition, name__value=ADDED_CHECK)
        assert _started_runs(workflow_recorder) == [
            _import_run(
                check_definition_id=added.id,
                repository_id=repository_id,
                commit=file_repo.repo.head.commit.hexsha,
            )
        ]
        assert _started_run_log_lines(caplog) == [
            f"Started a run of every member of the check definition '{ADDED_CHECK}': created"
        ]
