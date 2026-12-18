import ast
import inspect
import logging
import textwrap
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import Any, override

import pytest
from infrahub_sdk import Config, InfrahubClient
from infrahub_sdk.exceptions import ServerNotResponsiveError, TrackingGroupCleanupError, ValidationError
from infrahub_sdk.schema import NodeSchemaAPI, SchemaWarning, SchemaWarningKind, SchemaWarningType
from infrahub_sdk.schema.repository import (
    InfrahubJinja2TransformConfig,
    InfrahubRepositoryArtifactDefinitionConfig,
    InfrahubWatchConfig,
)
from infrahub_sdk.schema.validate import SchemaValidationWarningDetail
from typing_extensions import Self

from infrahub.core.constants import ContentType, RepositoryObjects
from infrahub.exceptions import TransformError
from infrahub.git import InfrahubRepository
from infrahub.git.import_errors import describe_import_error
from infrahub.git.integrator import (
    ImportProgress,
    ImportSummaryStep,
    InfrahubRepositoryIntegrator,
    SchemaLoadLogLine,
    collect_artifact_definitions,
    schema_load_log_lines,
    schema_load_warning_line,
    serialize_artifact_content,
    validate_jinja2_transform_against_schema,
)
from tests.helpers.schema.core_api import load_core_node_schema_api

TRANSFORM_JINJA2_SCHEMA = load_core_node_schema_api("CoreTransformJinja2")
ARTIFACT_DEFINITION_SCHEMA = load_core_node_schema_api("CoreArtifactDefinition")
SCHEMA_MANAGER = InfrahubClient(config=Config(address="http://mock")).schema
JINJA2_TRANSFORM = InfrahubJinja2TransformConfig(
    name="interfaces",
    query="device_inventory",
    template_path=Path("templates/interfaces.j2"),
    description="Interface configuration",
    watch=InfrahubWatchConfig(files=["templates/partials"]),
)
ARTIFACT_DEFINITION = InfrahubRepositoryArtifactDefinitionConfig(
    name="startup-config",
    artifact_name="startup",
    parameters={"device": "name__value"},
    content_type="text/plain",
    targets="edge_routers",
    transformation="interfaces",
)
UNNAMED_ARTIFACT_DEFINITION = InfrahubRepositoryArtifactDefinitionConfig(
    name="running-config",
    parameters={"device": "name__value"},
    content_type="text/plain",
    targets="edge_routers",
    transformation="interfaces",
)


def _without_attribute(schema: NodeSchemaAPI, attribute_name: str) -> NodeSchemaAPI:
    return schema.model_copy(
        update={"attributes": [attribute for attribute in schema.attributes if attribute.name != attribute_name]}
    )


@dataclass
class SerializationCase:
    name: str
    content: Any
    content_type: str
    expected: str


SERIALIZATION_CASES = [
    SerializationCase(
        name="dict_as_json",
        content={"key1": "value1"},
        content_type=ContentType.APPLICATION_JSON.value,
        expected='{\n  "key1": "value1"\n}',
    ),
    SerializationCase(
        name="dict_as_yaml",
        content={"key1": "value1"},
        content_type=ContentType.APPLICATION_YAML.value,
        expected="key1: value1\n",
    ),
    SerializationCase(
        name="string_as_text",
        content="Lorem ipsum",
        content_type=ContentType.TEXT_PLAIN.value,
        expected="Lorem ipsum",
    ),
    SerializationCase(
        name="empty_string_is_a_valid_payload",
        content="",
        content_type=ContentType.TEXT_PLAIN.value,
        expected="",
    ),
]


@pytest.mark.parametrize("case", SERIALIZATION_CASES, ids=lambda c: c.name)
def test_serialize_artifact_content(case: SerializationCase) -> None:
    assert (
        serialize_artifact_content(
            content=case.content,
            content_type=case.content_type,
            repository_name="my-repository",
            commit="d9b3b6f9e2c0a1d4e5f60718293a4b5c6d7e8f90",
            location="transform01.py::Transform01",
        )
        == case.expected
    )


def test_serialize_artifact_content_without_payload() -> None:
    with pytest.raises(
        TransformError, match=r"^The transform at transform01\.py::Transform01 did not return a payload$"
    ):
        serialize_artifact_content(
            content=None,
            content_type=ContentType.TEXT_PLAIN.value,
            repository_name="my-repository",
            commit="d9b3b6f9e2c0a1d4e5f60718293a4b5c6d7e8f90",
            location="transform01.py::Transform01",
        )


@dataclass
class ImportSummaryCase:
    name: str
    step: ImportSummaryStep | None
    expected: str


IMPORT_SUMMARY_CASES = [
    ImportSummaryCase(
        name="before_any_step",
        step=None,
        expected="Import of branch 'feature-x' stopped before any import step ran, so nothing was imported.",
    ),
    ImportSummaryCase(
        name="first_step",
        step=ImportSummaryStep.SCHEMA,
        expected=(
            "Import of branch 'feature-x' stopped while importing the schema. Completed: none. "
            "Not run: GraphQL queries; Python transforms; Jinja2 transforms; objects and menus; check definitions; "
            "generator definitions; artifact definitions; generator actions and trigger rules from object files; "
            "deletion of removed GraphQL queries, transforms, checks and generators."
        ),
    ),
    ImportSummaryCase(
        name="middle_step",
        step=ImportSummaryStep.OBJECTS,
        expected=(
            "Import of branch 'feature-x' stopped while importing objects and menus. "
            "Completed: schema; GraphQL queries; Python transforms; Jinja2 transforms. "
            "Not run: check definitions; generator definitions; artifact definitions; "
            "generator actions and trigger rules from object files; "
            "deletion of removed GraphQL queries, transforms, checks and generators."
        ),
    ),
    ImportSummaryCase(
        name="last_step",
        step=ImportSummaryStep.STALE_NODE_DELETION,
        expected=(
            "Import of branch 'feature-x' stopped while deleting removed GraphQL queries, transforms, checks and "
            "generators. Completed: schema; GraphQL queries; Python transforms; Jinja2 transforms; objects and menus; "
            "check definitions; generator definitions; artifact definitions; "
            "generator actions and trigger rules from object files. Not run: none."
        ),
    ),
]


@pytest.mark.parametrize("case", IMPORT_SUMMARY_CASES, ids=lambda c: c.name)
def test_import_summary_names_completed_and_skipped_steps(case: ImportSummaryCase) -> None:
    assert ImportProgress(step=case.step).summary(branch_name="feature-x") == case.expected


def test_apply_sets_every_summary_step_in_the_order_the_summary_lists_them() -> None:
    tree = ast.parse(textwrap.dedent(inspect.getsource(InfrahubRepositoryIntegrator.apply_import_plan)))
    assignments = sorted(
        (
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Attribute)
            and node.targets[0].attr == "step"
        ),
        key=lambda node: node.lineno,
    )

    assert [ast.unparse(node.value) for node in assignments] == [
        f"ImportSummaryStep.{step.name}" for step in ImportSummaryStep
    ]


def test_jinja2_transform_entry_matches_its_core_schema() -> None:
    validate_jinja2_transform_against_schema(
        schema_manager=SCHEMA_MANAGER, schema=TRANSFORM_JINJA2_SCHEMA, transform=JINJA2_TRANSFORM
    )


def test_jinja2_transform_entry_with_a_field_missing_from_the_schema_is_rejected() -> None:
    schema = _without_attribute(TRANSFORM_JINJA2_SCHEMA, "description")

    with pytest.raises(
        ValidationError,
        match=(
            r"^CoreTransformJinja2: description is not a valid value for CoreTransformJinja2\n"
            r"Jinja2 transform 'interfaces' \(templates/interfaces\.j2\)$"
        ),
    ) as error:
        validate_jinja2_transform_against_schema(
            schema_manager=SCHEMA_MANAGER, schema=schema, transform=JINJA2_TRANSFORM
        )

    assert describe_import_error(error.value) == (
        "Jinja2 transform 'interfaces' (templates/interfaces.j2): "
        "description is not a valid value for CoreTransformJinja2"
    )


def test_artifact_definition_entries_matching_their_core_schema_are_collected_by_name() -> None:
    assert collect_artifact_definitions(
        schema_manager=SCHEMA_MANAGER,
        schema=ARTIFACT_DEFINITION_SCHEMA,
        artifact_definitions=[ARTIFACT_DEFINITION, UNNAMED_ARTIFACT_DEFINITION],
    ) == {"startup-config": ARTIFACT_DEFINITION, "running-config": UNNAMED_ARTIFACT_DEFINITION}


def test_artifact_definition_entry_with_a_field_missing_from_the_schema_stops_the_collection() -> None:
    schema = _without_attribute(ARTIFACT_DEFINITION_SCHEMA, "artifact_name")

    with pytest.raises(
        ValidationError,
        match=(
            r"^CoreArtifactDefinition: artifact_name is not a valid value for CoreArtifactDefinition\n"
            r"Artifact definition 'startup-config'$"
        ),
    ) as error:
        collect_artifact_definitions(
            schema_manager=SCHEMA_MANAGER,
            schema=schema,
            artifact_definitions=[UNNAMED_ARTIFACT_DEFINITION, ARTIFACT_DEFINITION],
        )

    assert describe_import_error(error.value) == (
        "Artifact definition 'startup-config': artifact_name is not a valid value for CoreArtifactDefinition"
    )


REFUSED_OBJECT_ID = "17d5e3f4-1a2b-4c6d-8e9f-0a1b2c3d4e5f"
REFUSAL_REASON = "Cannot delete BuiltinTag. It is linked to mandatory relationship tags on node TestingPerson"


@dataclass
class TrackingCall:
    identifier: str | None
    branch: str | None
    delete_unused_nodes: bool
    group_type: str | None
    group_params: dict[str, Any] | None


class RecordingTrackingClient(InfrahubClient):
    """Records the tracking context each import phase opens, and closes it cleanly."""

    def __init__(self) -> None:
        super().__init__(config=Config(address="http://mock"))
        self.tracking_calls: list[TrackingCall] = []

    @override
    def start_tracking(
        self,
        identifier: str | None = None,
        params: dict[str, Any] | None = None,
        delete_unused_nodes: bool = False,
        group_type: str | None = None,
        group_params: dict[str, Any] | None = None,
        branch: str | None = None,
    ) -> Self:
        self.tracking_calls.append(
            TrackingCall(
                identifier=identifier,
                branch=branch,
                delete_unused_nodes=delete_unused_nodes,
                group_type=group_type,
                group_params=group_params,
            )
        )
        return self

    @override
    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        return None


class RefusingTrackingClient(RecordingTrackingClient):
    """A client whose server refuses to delete the objects the phase no longer tracks."""

    @override
    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        raise TrackingGroupCleanupError(failures={REFUSED_OBJECT_ID: REFUSAL_REASON})


class UnreachableTrackingClient(RecordingTrackingClient):
    """A client whose cleanup is interrupted by something that is not about any object."""

    @override
    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        raise ServerNotResponsiveError(url="http://mock/graphql/main")


class TestImportFilePaths:
    @pytest.fixture(autouse=True)
    def run_logger(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr("infrahub.git.integrator.get_run_logger", lambda: logging.getLogger("test"))

    async def test_refused_cleanup_does_not_abort_the_phase(
        self, git_repo_01: InfrahubRepository, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Importing objects is one phase of several, so a refused deletion must not end the import.

        The refused objects stay in the tracking group and the next import retries them.
        """
        client = RefusingTrackingClient()
        git_repo_01.client = client

        with caplog.at_level(logging.WARNING, logger="test"):
            await git_repo_01._import_file_paths(
                branch_name="main", commit="", files_pathes=[], object_type=RepositoryObjects.OBJECT
            )

        assert client.tracking_calls == [
            TrackingCall(
                identifier=f"group-repo-object-{git_repo_01.id}",
                branch="main",
                delete_unused_nodes=True,
                group_type="CoreRepositoryGroup",
                group_params={"content": "object", "repository": str(git_repo_01.id)},
            )
        ]
        assert caplog.messages == [
            f"Unable to delete 1 object(s) no longer defined in the repository: {REFUSED_OBJECT_ID} ({REFUSAL_REASON})"
        ]

    async def test_interrupted_cleanup_fails_the_phase(self, git_repo_01: InfrahubRepository) -> None:
        """Only a refusal is recoverable; an unreachable server must still fail the import."""
        git_repo_01.client = UnreachableTrackingClient()

        with pytest.raises(ServerNotResponsiveError, match=r"^Unable to read from 'http://mock/graphql/main'\.$"):
            await git_repo_01._import_file_paths(
                branch_name="main", commit="", files_pathes=[], object_type=RepositoryObjects.OBJECT
            )


@pytest.mark.parametrize(
    ("kinds", "expected"),
    [
        pytest.param(
            [SchemaWarningKind(kind="TestingWidget", field="name"), SchemaWarningKind(kind="TestingGadget")],
            "schema load: the value is ignored (TestingWidget.name, TestingGadget)",
            id="with-kinds",
        ),
        pytest.param([], "schema load: the value is ignored", id="without-kinds"),
    ],
)
def test_schema_load_warning_line_names_the_kinds_only_when_the_warning_has_some(
    kinds: list[SchemaWarningKind], expected: str
) -> None:
    warning = SchemaWarning(type=SchemaWarningType.IGNORED_VALUE, kinds=kinds, message="the value is ignored")

    assert schema_load_warning_line(warning=warning) == expected


def test_schema_load_warning_line_names_the_kind_of_a_renamed_warning() -> None:
    warning = SchemaWarning.model_validate(
        {
            "type": "renamed",
            "kinds": [{"kind": "DcimDevice"}],
            "message": "Renamed from 'InfraDevice' through 'migrate'",
        }
    )

    assert warning.type is SchemaWarningType.RENAMED
    assert schema_load_warning_line(warning=warning) == (
        "schema load: Renamed from 'InfraDevice' through 'migrate' (DcimDevice)"
    )


def test_schema_load_warning_line_names_every_kind_of_a_migrate_not_found_warning() -> None:
    message = (
        "No previous name in 'migrate' was found, so the elements are created. This is expected on a new environment; "
        "on an environment that has the previous names, check the entries for a typo"
    )
    warning = SchemaWarning.model_validate(
        {
            "type": "migrate_not_found",
            "kinds": [{"kind": "DcimDevice"}, {"kind": "DcimDevice", "field": "hostname"}],
            "message": message,
        }
    )

    assert warning.type is SchemaWarningType.MIGRATE_NOT_FOUND
    assert schema_load_warning_line(warning=warning) == f"schema load: {message} (DcimDevice, DcimDevice.hostname)"


def test_schema_load_warning_line_accepts_a_warning_of_an_unknown_type() -> None:
    warning = SchemaWarning.model_validate(
        {"type": "future_type", "kinds": [{"kind": "TestingWidget"}], "message": "a newer server warns"}
    )

    assert warning.type == "future_type"
    assert schema_load_warning_line(warning=warning) == "schema load: a newer server warns (TestingWidget)"


def test_schema_load_log_lines_log_a_rename_as_information_and_other_warnings_as_warnings() -> None:
    warnings = [
        SchemaWarning.model_validate(
            {"type": "renamed", "kinds": [{"kind": "DcimDevice"}], "message": "Renamed from 'InfraDevice'"}
        ),
        SchemaWarning.model_validate(
            {"type": "migrate_not_found", "kinds": [{"kind": "DcimRack"}], "message": "No previous name was found"}
        ),
    ]

    assert schema_load_log_lines(warnings=warnings, validation_warnings=[]) == [
        SchemaLoadLogLine(level=logging.INFO, message="schema load: Renamed from 'InfraDevice' (DcimDevice)"),
        SchemaLoadLogLine(level=logging.WARNING, message="schema load: No previous name was found (DcimRack)"),
    ]


def test_schema_load_log_lines_log_a_warning_of_an_unknown_type() -> None:
    warnings = [
        SchemaWarning.model_validate(
            {"type": "future_type", "kinds": [{"kind": "TestingWidget"}], "message": "a newer server warns"}
        )
    ]

    assert schema_load_log_lines(warnings=warnings, validation_warnings=[]) == [
        SchemaLoadLogLine(level=logging.WARNING, message="schema load: a newer server warns (TestingWidget)")
    ]


def test_schema_load_log_lines_leave_out_the_read_only_field_warnings_already_logged() -> None:
    validation_warnings = [
        SchemaValidationWarningDetail(
            field="nodes[0].attributes[0].inherited",
            name="inherited",
            kind="DcimDevice",
            element="hostname",
            message="'inherited' is read-only",
        )
    ]
    warnings = [
        SchemaWarning.model_validate(
            {
                "type": "deprecation",
                "kinds": [{"kind": "DcimDevice", "field": "hostname"}],
                "message": "'inherited' is a read-only field, the submitted value is ignored",
            }
        ),
        SchemaWarning.model_validate(
            {
                "type": "future_type",
                "kinds": [],
                "message": "'inherited' is a read-only field, the submitted value is ignored",
            }
        ),
    ]

    assert schema_load_log_lines(warnings=warnings, validation_warnings=validation_warnings) == [
        SchemaLoadLogLine(
            level=logging.WARNING,
            message="schema load: 'inherited' is a read-only field, the submitted value is ignored",
        )
    ]
