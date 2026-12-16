from __future__ import annotations

import hashlib
import importlib
import logging
import sys
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from enum import Enum, StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx
import ujson
import yaml
from infrahub_sdk import InfrahubClient  # noqa: TC002
from infrahub_sdk.exceptions import Error as SdkError
from infrahub_sdk.exceptions import ModuleImportError, NodeNotFoundError, TrackingGroupCleanupError, ValidationError
from infrahub_sdk.graphql.query_renderer import render_query
from infrahub_sdk.node import InfrahubNode
from infrahub_sdk.protocols import (
    CoreArtifact,
    CoreArtifactDefinition,
    CoreCheckDefinition,
    CoreGeneratorDefinition,
    CoreGenericRepository,
    CoreGraphQLQuery,
    CoreTransformation,
    CoreTransformJinja2,
    CoreTransformPython,
)
from infrahub_sdk.schema import SchemaWarningType
from infrahub_sdk.schema.repository import (
    InfrahubCheckDefinitionConfig,
    InfrahubGeneratorDefinitionConfig,
    InfrahubJinja2TransformConfig,
    InfrahubPythonTransformConfig,
    InfrahubRepositoryConfig,
    InfrahubRepositoryGraphQLConfig,
    InfrahubWatchConfig,
)
from infrahub_sdk.schema.validate import SchemaValidationWarningDetail
from infrahub_sdk.schema.validate import validate_schema as validate_write_schema
from infrahub_sdk.spec.menu import MenuFile
from infrahub_sdk.spec.object import ObjectFile
from infrahub_sdk.template import Jinja2Template
from infrahub_sdk.template.exceptions import JinjaTemplateError
from infrahub_sdk.template.filters import ExecutionContext
from infrahub_sdk.utils import compare_lists
from infrahub_sdk.yaml import InfrahubFile, SchemaFile
from prefect import flow, task
from prefect.cache_policies import NONE
from prefect.logging import get_run_logger
from prefect.utilities.annotations import quote
from pydantic import BaseModel, Field
from pydantic import ValidationError as PydanticValidationError

from infrahub import config, lock
from infrahub.artifacts.encryption import record_artifact_encryption
from infrahub.auth.session import AnonymousSession
from infrahub.checks.branch_schema import client_branch_has_check_instances
from infrahub.checks.models import CheckDefinitionRunSource, RequestCheckDefinitionRun
from infrahub.context import InfrahubContext
from infrahub.core.constants import ArtifactStatus, ContentType, InfrahubKind, RepositoryObjects, RepositorySyncStatus
from infrahub.core.registry import registry
from infrahub.core.schema.read_only_fields import read_only_field_warnings
from infrahub.events.artifact_action import ArtifactCreatedEvent, ArtifactUpdatedEvent
from infrahub.events.models import EventMeta
from infrahub.events.repository_action import CommitUpdatedEvent
from infrahub.exceptions import (
    CheckError,
    CommitNotFoundError,
    RepositoryConfigurationError,
    RepositoryConnectionError,
    RepositoryCredentialsError,
    RepositoryError,
    RepositoryInvalidFileSystemError,
    TransformError,
)
from infrahub.git.activity.factory import ACTIVE_RUNS
from infrahub.git.activity.models import RepositoryActivityPhase
from infrahub.git.base import InfrahubRepositoryBase, extract_repo_file_information
from infrahub.git.closure_builder.canonicalizer import canonicalize_path
from infrahub.git.closure_builder.dispatcher import build_default_closure_builder
from infrahub.git.fingerprint.composer import (
    ArtifactDefinitionFingerprintInput,
    CheckDefinitionFingerprintInput,
    FingerprintComposer,
    GeneratorDefinitionFingerprintInput,
    Jinja2TransformationFingerprintInput,
    PythonTransformationFingerprintInput,
    QueryFingerprintInput,
    build_fingerprint_composer,
)
from infrahub.git.import_errors import RepositoryImportError, import_entry, log_import_failure
from infrahub.git.jinja2_entry_template import validate_jinja2_entry_template
from infrahub.log import get_logger
from infrahub.workers.dependencies import get_event_service, get_workflow
from infrahub.workflows.catalogue import REQUEST_CHECK_DEFINITION_RUN
from infrahub.workflows.utils import add_tags

if TYPE_CHECKING:
    import builtins
    import types
    from collections.abc import AsyncGenerator, Mapping

    from infrahub_sdk.checks import InfrahubCheck
    from infrahub_sdk.ctl.utils import YamlFileVar
    from infrahub_sdk.protocols_base import CoreNode
    from infrahub_sdk.schema import InfrahubSchemaBase, MainSchemaTypesAPI, SchemaWarning
    from infrahub_sdk.schema.repository import InfrahubRepositoryArtifactDefinitionConfig
    from infrahub_sdk.transforms import InfrahubTransform
    from infrahub_sdk.yaml import LocalFile

    from infrahub.artifacts.models import CheckArtifactCreate
    from infrahub.git.closure_builder.result import ClosureResult
    from infrahub.git.models import RequestArtifactGenerate


class ArtifactGenerateResult(BaseModel):
    changed: bool
    checksum: str
    storage_id: str
    artifact_id: str


class InfrahubRepositoryJinja2(InfrahubJinja2TransformConfig):
    repository: str
    dependencies: list[str] = Field(default_factory=list)
    dependencies_complete: bool = False

    @property
    def payload(self) -> dict[str, Any]:
        # `watch` is an SDK-config-only field that drives closure detection; it is not a
        # graph attribute, so it must not reach the node create/update payload.
        data = self.model_dump(exclude_none=True, exclude={"watch"})
        data["template_path"] = self.template_path_value
        return data


class CheckDefinitionInformation(BaseModel):
    name: str
    """Name of the check"""

    repository: str = "self"
    """ID of the associated repository or self"""

    query: str
    """ID or name of the GraphQL Query associated with this Check"""

    file_path: str
    """Path to the python file within the repo"""

    class_name: str
    """Name of the Python Class"""

    check_class: Any
    """Python Class of the Check"""

    timeout: int
    """Timeout for the Check."""

    parameters: dict | None = None
    """Additional Parameters to extract from each target (if targets is provided)"""

    targets: str | None = Field(default=None, description="Targets if not a global check")


class TransformPythonInformation(BaseModel):
    name: str
    """Name of the Transform"""

    repository: str
    """ID or name of the repository this Transform is assocated with"""

    file_path: str
    """file_path of the TransformFunction within the repository"""

    query: str
    """ID or name of the GraphQLQuery this Transform is assocated with"""

    class_name: str
    """Name of the Python Class of the Transform Function"""

    transform_class: Any
    """Python Class of the Transform"""

    timeout: int
    """Timeout for the function."""

    convert_query_response: bool = Field(
        ..., description="Indicate if the transform should convert the query response to InfrahubNode objects"
    )

    description: str | None = None
    """Description of the Transform"""

    watch: InfrahubWatchConfig | None = None
    """The `watch` config declared in the manifest, driving fingerprint stability."""

    dependencies: list[str] = Field(default_factory=list)
    dependencies_complete: bool = False


@dataclass
class GeneratorDefinitionWithClosure:
    """A generator definition read from disk, paired with the dependency closure computed for it.

    The closure is computed at build time while the worktree is in scope and travels with its
    config so the downstream apply step never has to recompute it or look it up by name.
    """

    config: InfrahubGeneratorDefinitionConfig
    closure: ClosureResult


@dataclass
class CheckDefinitionWithClosure:
    """A check definition read from disk, paired with its `watch` block and the dependency closure computed for it.

    The closure is computed at build time while the worktree is in scope, so the apply step never recomputes it.
    """

    information: CheckDefinitionInformation
    watch: InfrahubWatchConfig | None
    closure: ClosureResult


@dataclass(frozen=True)
class CheckDefinitionFingerprintState:
    """The dependency files and the fingerprint of a check definition, stored only on a branch whose schema has them."""

    dependencies: list[str]
    dependencies_complete: bool
    fingerprint: str


class CheckDefinitionImportReason(StrEnum):
    """Why an import runs every member of a check definition on the default branch."""

    CREATED = "created"
    DEFINITION_CHANGED = "definition changed"
    DEPENDENCIES_CHANGED = "dependency files changed"
    FINGERPRINT_CHANGED = "fingerprint changed"
    FIRST_FINGERPRINT = "first fingerprint"


@dataclass(frozen=True)
class ImportedCheckDefinition:
    """A check definition that an import created or changed, with the reasons."""

    definition_id: str
    name: str
    query_id: str | None
    reasons: tuple[CheckDefinitionImportReason, ...]

    @property
    def reasons_label(self) -> str:
        return ", ".join(self.reasons)


@dataclass(frozen=True)
class CheckDefinitionImportResult:
    """The check definitions an import created or changed, and those the repository no longer declares."""

    changed: list[ImportedCheckDefinition] = field(default_factory=list)
    stale: dict[str, CoreCheckDefinition] = field(default_factory=dict)


@dataclass
class ObjectImportPlan:
    """The desired state of a branch's objects, built by reading the pinned commit worktree.

    Holds no graph state, only what was read from disk, so it can be built without serialization and
    then applied to the graph under the repository lock.
    """

    infrahub_branch_name: str
    commit: str
    config_file: InfrahubRepositoryConfig
    query_strings: dict[str, str]
    transform_definitions: list[TransformPythonInformation]
    jinja2_definitions: dict[str, InfrahubRepositoryJinja2]
    check_definitions: list[CheckDefinitionWithClosure]
    generator_definitions: list[GeneratorDefinitionWithClosure]
    artifact_definitions: dict[str, InfrahubRepositoryArtifactDefinitionConfig]


class ImportSummaryStep(Enum):
    """A step of a branch import as named in the summary logged on failure, in the order the steps run."""

    SCHEMA = ("schema", "importing the schema")
    GRAPHQL_QUERIES = ("GraphQL queries", "importing GraphQL queries")
    PYTHON_TRANSFORMS = ("Python transforms", "importing Python transforms")
    JINJA2_TRANSFORMS = ("Jinja2 transforms", "importing Jinja2 transforms")
    OBJECTS = ("objects and menus", "importing objects and menus")
    CHECK_DEFINITIONS = ("check definitions", "importing check definitions")
    GENERATOR_DEFINITIONS = ("generator definitions", "importing generator definitions")
    ARTIFACT_DEFINITIONS = ("artifact definitions", "importing artifact definitions")
    DEFERRED_OBJECTS = (
        "generator actions and trigger rules from object files",
        "importing generator actions and trigger rules from object files",
    )
    STALE_NODE_DELETION = (
        "deletion of removed GraphQL queries, transforms, checks and generators",
        "deleting removed GraphQL queries, transforms, checks and generators",
    )

    def __init__(self, label: str, activity: str) -> None:
        self.label = label
        self.activity = activity


@dataclass
class ImportProgress:
    """The step a branch import is running, so a failure can name what completed and what did not run."""

    step: ImportSummaryStep | None = None

    def summary(self, branch_name: str) -> str:
        if self.step is None:
            return f"Import of branch '{branch_name}' stopped before any import step ran, so nothing was imported."
        steps = list(ImportSummaryStep)
        position = steps.index(self.step)
        # Semicolons separate the steps because some step labels contain commas.
        completed = "; ".join(step.label for step in steps[:position]) or "none"
        not_run = "; ".join(step.label for step in steps[position + 1 :]) or "none"
        return (
            f"Import of branch '{branch_name}' stopped while {self.step.activity}. "
            f"Completed: {completed}. Not run: {not_run}."
        )


def serialize_artifact_content(
    content: Any, content_type: str, repository_name: str, commit: str, location: str
) -> str:
    """Convert the payload returned by a transform into the content stored for an artifact.

    Raises:
        TransformError: When the transform returned no payload.

    """
    if content is None:
        raise TransformError(
            repository_name=repository_name,
            commit=commit,
            location=location,
            message=f"The transform at {location} did not return a payload",
        )

    if content_type == ContentType.APPLICATION_JSON.value and isinstance(content, dict):
        return ujson.dumps(content, indent=2)
    if content_type == ContentType.APPLICATION_YAML.value and isinstance(content, dict):
        return yaml.dump(content, indent=2)

    return str(content)


def _graphql_query_label(query_config: InfrahubRepositoryGraphQLConfig) -> str:
    return f"GraphQL query '{query_config.name}' ({query_config.file_path})"


def _jinja2_transform_label(name: str, template_path: Path | str) -> str:
    return f"Jinja2 transform '{name}' ({template_path})"


def _python_transform_label(name: str, file_path: Path | str) -> str:
    return f"Python transform '{name}' ({file_path})"


def _check_definition_label(name: str, file_path: Path | str) -> str:
    return f"Check definition '{name}' ({file_path})"


def _generator_definition_label(name: str, file_path: Path | str) -> str:
    return f"Generator definition '{name}' ({file_path})"


def _artifact_definition_label(name: str) -> str:
    return f"Artifact definition '{name}'"


def _schema_label(path: Path | str) -> str:
    return f"Schema '{path}'"


def schema_load_warning_line(warning: SchemaWarning) -> str:
    """Return the task log line of a warning that a schema load returned, naming its kinds when it has some."""
    line = f"schema load: {warning.message}"
    if not warning.kinds:
        return line
    return f"{line} ({', '.join(kind.display for kind in warning.kinds)})"


@dataclass(frozen=True)
class SchemaLoadLogLine:
    level: int
    message: str


def schema_load_log_lines(
    warnings: list[SchemaWarning], validation_warnings: list[SchemaValidationWarningDetail]
) -> list[SchemaLoadLogLine]:
    """Return the task log lines of the warnings that a schema load returned.

    The server repeats the read-only field warnings that the validation before the load already logged, so those are
    left out. A rename is information, not a problem, so it is logged at info level.
    """
    logged_messages = {
        (warning.type.value, warning.message) for warning in read_only_field_warnings(details=validation_warnings)
    }
    lines: list[SchemaLoadLogLine] = []
    for warning in warnings:
        warning_type = warning.type.value if isinstance(warning.type, Enum) else warning.type
        if (warning_type, warning.message) in logged_messages:
            continue
        level = logging.INFO if warning_type == SchemaWarningType.RENAMED.value else logging.WARNING
        lines.append(SchemaLoadLogLine(level=level, message=schema_load_warning_line(warning=warning)))
    return lines


def validate_jinja2_transform_against_schema(
    schema_manager: InfrahubSchemaBase, schema: MainSchemaTypesAPI, transform: InfrahubJinja2TransformConfig
) -> None:
    """Check that every field the Jinja2 transform entry sets is an attribute or relationship of its kind.

    Raises:
        ValidationError: When a field is missing from the schema, with the entry's label as a note.

    """
    with import_entry(_jinja2_transform_label(transform.name, transform.template_path)):
        schema_manager.validate_data_against_schema(
            schema=schema, data=transform.model_dump(exclude_none=True, exclude={"watch"})
        )


def collect_artifact_definitions(
    schema_manager: InfrahubSchemaBase,
    schema: MainSchemaTypesAPI,
    artifact_definitions: list[InfrahubRepositoryArtifactDefinitionConfig],
) -> dict[str, InfrahubRepositoryArtifactDefinitionConfig]:
    """Index the artifact definition entries by name, checking that every field each sets is in its kind's schema.

    Raises:
        ValidationError: When a field of an entry is missing from the schema, with the entry's label as a note.

    """
    collected: dict[str, InfrahubRepositoryArtifactDefinitionConfig] = {}
    for artifact_definition in artifact_definitions:
        with import_entry(_artifact_definition_label(artifact_definition.name)):
            schema_manager.validate_data_against_schema(
                schema=schema, data=artifact_definition.model_dump(exclude_none=True)
            )
        collected[artifact_definition.name] = artifact_definition
    return collected


def _repository_file_label(file: LocalFile, worktree_directory: Path) -> str:
    label = _repository_path_label(path=file.location, worktree_directory=worktree_directory)
    if file.document_position is not None:
        return f"{label} (document {file.document_position})"
    return label


def _repository_path_label(path: Path, worktree_directory: Path) -> str:
    location = path.relative_to(worktree_directory) if path.is_relative_to(worktree_directory) else path
    return f"File '{location}'"


class InfrahubRepositoryIntegrator(InfrahubRepositoryBase):
    """This class provides interfaces to read and process information from .infrahub.yml files and can perform.

    actions for objects defined within those files.

    This class will later be broken out from the "InfrahubRepository" based classes and instead be a separate
    class that uses an "InfrahubRepository" or "InfrahubReadOnlyRepository" as input
    """

    def _has_valid_local_directories(self) -> bool:
        """Return whether the local clone is usable, without raising when it is simply absent."""
        try:
            self.validate_local_directories()
        except RepositoryInvalidFileSystemError:
            return False
        return True

    def _local_copy_needs_cloning(self) -> bool:
        """Return whether the local copy has to be cloned, because it is absent or present but unusable."""
        try:
            self.validate_local_directories()
        except RepositoryInvalidFileSystemError:
            return True
        except RepositoryError as exc:
            get_logger().warning("Replacing an unusable local copy", repository=self.name, reason=exc.message)
            return True
        return False

    async def initialize_local(self, commit: str | None = None) -> None:
        """Bring this worker's local copy in line with the repository, cloning it if it is missing.

        Raises:
            CommitNotFoundError: When the requested commit is absent from the local clone and cannot
                be fetched from the remote.

        """
        log = get_logger()
        if not self._has_valid_local_directories():
            await self.ensure_location_is_defined()
            # Cloning deletes and rebuilds the shared on-disk copy, so it has to be serialized.
            async with lock.registry.get(name=self.name, namespace="repository"):
                # The copy was absent a moment ago, so a broken one now was left by a failed concurrent clone.
                if self._local_copy_needs_cloning():
                    # A Repo opened on the copy being replaced would keep reading its deleted object store.
                    if self.cache_repo is not None:
                        self.cache_repo.close()
                        self.cache_repo = None
                    # A read-only repository's ref can be deleted upstream while Infrahub keeps its imported
                    # commit, so the clone must succeed for this worker to report the ref missing.
                    await self.create_locally(
                        checkout_ref=await self.resolve_checkout_ref(),
                        infrahub_branch_name=self.infrahub_branch_name,
                        update_commit_value=False,
                        allow_missing_checkout_ref=self.is_read_only,
                    )
                    self.reinitialized = True
                    log.info(f"Initialized the local directory for {self.name}.")

        # An existing clone keeps whatever origin URL it was first cloned with, so re-point it when the
        # configured location has since changed, so subsequent fetches target the current remote.
        if self.location and self.has_origin:
            git_repo = self.get_git_repo_main()
            if git_repo.remotes.origin.url != self.location:
                async with lock.registry.get(name=self.name, namespace="repository"):
                    git_repo.remotes.origin.set_url(self.location)
                    await self.fetch()

        if commit:
            try:
                self.get_commit_worktree(commit=commit)
            except CommitNotFoundError:
                if not self.has_origin:
                    raise
                # The commit may exist on the remote but not yet in this worker's clone.
                # Fetch under the repository lock, which serializes shared-clone mutations, and retry.
                async with lock.registry.get(name=self.name, namespace="repository"):
                    await self.fetch()
                    self.get_commit_worktree(commit=commit)

        log.debug(
            f"Initiated the object on an existing directory for {self.name}",
        )

    async def ensure_location_is_defined(self) -> None:
        if self.location:
            return
        client = self.sdk
        repo = await client.get(
            kind=CoreGenericRepository, name__value=self.name, exclude=["tags", "credential"], raise_when_missing=True
        )
        self.location = repo.location.value

    @flow(name="import-object-from-file", flow_run_name="Import objects")
    async def import_objects_from_files(
        self,
        infrahub_branch_name: str,
        git_branch_name: str | None = None,
        commit: str | None = None,
        activity_run_id: str | None = None,
    ) -> None:
        """Build the import of a branch, then apply it.

        Args:
            activity_run_id: The run, started by the caller in this process, that the build and apply steps are
                reported to. Nothing is reported without it.

        Raises:
            ActiveRunNotFoundError: When this process tracks no activity run with that id.

        """
        activity = ACTIVE_RUNS.get(run_id=activity_run_id) if activity_run_id else None
        if activity:
            await activity.set_phase(phase=RepositoryActivityPhase.BUILDING, branch_name=infrahub_branch_name)
        plan = await self.build_import_plan(
            infrahub_branch_name=infrahub_branch_name, git_branch_name=git_branch_name, commit=commit
        )
        if activity:
            await activity.set_phase(phase=RepositoryActivityPhase.APPLYING, branch_name=infrahub_branch_name)
        await self.apply_import_plan(plan)

    async def build_import_plan(
        self, infrahub_branch_name: str, git_branch_name: str | None = None, commit: str | None = None
    ) -> ObjectImportPlan:
        """Build the desired state of a branch's objects by reading the pinned commit worktree.

        Performs no graph mutation other than recording that a sync is in progress, so the expensive
        worktree reads and module imports do not need to be serialized against concurrent imports.

        Raises:
            RepositoryConnectionError: When the remote repository is unreachable.
            RepositoryCredentialsError: When the credentials for the remote repository are invalid.
            RepositoryImportError: When building the import fails for any other reason.

        """
        async with self._import_failure_boundary(branch_name=infrahub_branch_name):
            await add_tags(branches=[infrahub_branch_name], nodes=[str(self.id)])
            if not commit:
                commit = self.get_commit_value(branch_name=git_branch_name or infrahub_branch_name)
            self.create_commit_worktree(commit)
            await self._update_sync_status(branch_name=infrahub_branch_name, status=RepositorySyncStatus.SYNCING)

            config_file = await self.get_repository_config(branch_name=infrahub_branch_name, commit=commit)
            query_strings = await self._build_graphql_query_definitions(commit=commit, config_file=config_file)
            transform_definitions = await self._build_python_transform_definitions(
                branch_name=infrahub_branch_name, commit=commit, config_file=config_file
            )
            jinja2_definitions = await self._build_jinja2_transform_definitions(
                branch_name=infrahub_branch_name, commit=commit, config_file=config_file
            )
            check_definitions = await self._build_python_check_definitions(
                branch_name=infrahub_branch_name, commit=commit, config_file=config_file
            )
            generator_definitions = await self._build_generator_definitions(
                branch_name=infrahub_branch_name, commit=commit, config_file=config_file
            )
            artifact_definitions = await self._build_artifact_definitions(
                branch_name=infrahub_branch_name, config_file=config_file
            )

        return ObjectImportPlan(
            infrahub_branch_name=infrahub_branch_name,
            commit=commit,
            config_file=config_file,
            query_strings=query_strings,
            transform_definitions=transform_definitions,
            jinja2_definitions=jinja2_definitions,
            check_definitions=check_definitions,
            generator_definitions=generator_definitions,
            artifact_definitions=artifact_definitions,
        )

    async def apply_import_plan(
        self, plan: ObjectImportPlan, sync_status: RepositorySyncStatus = RepositorySyncStatus.IN_SYNC
    ) -> None:
        """Apply a previously built plan to the graph: schema, queries, transforms, objects, definitions.

        Performs every graph mutation of the import, so it must run serialized against any concurrent
        import of the same repository.

        Args:
            plan: The objects to import.
            sync_status: The status left on the branch once every object is imported.

        Raises:
            RepositoryConnectionError: When the remote repository is unreachable.
            RepositoryCredentialsError: When the credentials for the remote repository are invalid.
            RepositoryImportError: When applying the import fails for any other reason.
            Exception: When setting the branch's final status or sending the commit event fails after the
                import completed; the branch is not set to `ERROR_IMPORT` then.

        """
        check_import = CheckDefinitionImportResult()
        try:
            async with self._import_failure_boundary(branch_name=plan.infrahub_branch_name) as progress:
                progress.step = ImportSummaryStep.SCHEMA
                # A single composer instance is threaded through every phase so a dependent
                # definition composes the fingerprint freshly computed for its inputs in the
                # same import, in dependency order: queries, then transformations and generator
                # definitions, then artifact definitions.
                fingerprint_composer = self._build_fingerprint_composer(commit=plan.commit)

                await self.import_schema_files(
                    branch_name=plan.infrahub_branch_name, commit=plan.commit, config_file=plan.config_file
                )
                if plan.config_file.schemas:
                    await self.sdk.schema.all(branch=plan.infrahub_branch_name, refresh=True)
                progress.step = ImportSummaryStep.GRAPHQL_QUERIES
                stale_queries = await self._apply_graphql_query_definitions(
                    branch_name=plan.infrahub_branch_name,
                    local_queries=plan.query_strings,
                    fingerprint_composer=fingerprint_composer,
                    config_file=plan.config_file,
                )
                # Transforms must be registered before objects so that an object referencing a transform
                # defined in the same repository resolves during import.
                progress.step = ImportSummaryStep.PYTHON_TRANSFORMS
                stale_python_transforms = await self._apply_python_transform_definitions(
                    branch_name=plan.infrahub_branch_name,
                    definitions=plan.transform_definitions,
                    fingerprint_composer=fingerprint_composer,
                )
                progress.step = ImportSummaryStep.JINJA2_TRANSFORMS
                stale_jinja2_transforms = await self._apply_jinja2_transform_definitions(
                    branch_name=plan.infrahub_branch_name,
                    local_transforms=plan.jinja2_definitions,
                    fingerprint_composer=fingerprint_composer,
                )
                progress.step = ImportSummaryStep.OBJECTS
                await self.import_objects(
                    branch_name=plan.infrahub_branch_name,
                    commit=plan.commit,
                    config_file=plan.config_file,
                )
                # Checks, generators and artifact definitions are imported after objects because their
                # targets reference groups that are defined as objects in the repository.
                progress.step = ImportSummaryStep.CHECK_DEFINITIONS
                await self._apply_python_check_definitions(
                    branch_name=plan.infrahub_branch_name,
                    definitions=plan.check_definitions,
                    fingerprint_composer=fingerprint_composer,
                    result=check_import,
                )
                progress.step = ImportSummaryStep.GENERATOR_DEFINITIONS
                stale_generators = await self._apply_generator_definitions(
                    branch_name=plan.infrahub_branch_name,
                    definitions=plan.generator_definitions,
                    fingerprint_composer=fingerprint_composer,
                )
                progress.step = ImportSummaryStep.ARTIFACT_DEFINITIONS
                await self._apply_artifact_definitions(
                    branch_name=plan.infrahub_branch_name,
                    local_artifact_defs=plan.artifact_definitions,
                    fingerprint_composer=fingerprint_composer,
                )
                # Generator actions and trigger rules are imported last: they reference the definitions
                # created above, which in turn reference groups imported as objects, forming a cycle a
                # single objects pass cannot satisfy on a first import.
                progress.step = ImportSummaryStep.DEFERRED_OBJECTS
                await self.import_deferred_objects(
                    branch_name=plan.infrahub_branch_name,
                    commit=plan.commit,
                    config_file=plan.config_file,
                )
                # A mandatory relationship blocks deleting its peer, so a removed node is deleted only
                # after everything still declared has been re-pointed, and before the nodes it references.
                progress.step = ImportSummaryStep.STALE_NODE_DELETION
                stale_nodes_in_delete_order: list[Mapping[str, CoreNode]] = [
                    stale_generators,
                    check_import.stale,
                    stale_python_transforms,
                    stale_jinja2_transforms,
                    stale_queries,
                ]
                for stale_nodes in stale_nodes_in_delete_order:
                    await self._delete_stale_nodes(branch_name=plan.infrahub_branch_name, nodes=stale_nodes)
        except (RepositoryConnectionError, RepositoryCredentialsError, RepositoryImportError):
            # The new fingerprints are already saved, so importing the same commit again would not run these definitions.
            await self._start_imported_check_definition_runs(
                infrahub_branch_name=plan.infrahub_branch_name, commit=plan.commit, check_import=check_import
            )
            raise

        # Outside the boundary: once every object is imported, a later failure must not mark the branch as failed.
        await self._update_sync_status(branch_name=plan.infrahub_branch_name, status=sync_status)

        # A re-cloned copy can still change check definitions in the graph, and a skipped first fingerprint never recurs.
        await self._start_imported_check_definition_runs(
            infrahub_branch_name=plan.infrahub_branch_name, commit=plan.commit, check_import=check_import
        )

        if self.reinitialized:
            return

        await self.announce_commit_update(infrahub_branch_name=plan.infrahub_branch_name, commit=plan.commit)

    async def announce_commit_update(self, infrahub_branch_name: str, commit: str) -> None:
        """Send the event that the repository's objects on the branch now come from `commit`."""
        infrahub_branch = registry.get_branch_from_registry(branch=infrahub_branch_name)
        event_context = InfrahubContext.init(branch=infrahub_branch, account=AnonymousSession()).to_event_context()
        event_service = await get_event_service()
        await event_service.send(
            CommitUpdatedEvent(
                commit=commit,
                repository_name=self.name,
                repository_id=str(self.id),
                meta=EventMeta(branch=infrahub_branch, context=event_context),
            )
        )

    async def run_imported_check_definitions(
        self, infrahub_branch_name: str, commit: str, check_import: CheckDefinitionImportResult
    ) -> None:
        """Run every member of each check definition the import created or changed, on the default branch only.

        The runs use the imported commit, because the caller records it on the repository only after the import.
        """
        if infrahub_branch_name != registry.default_branch or not check_import.changed:
            return

        log = get_run_logger()
        infrahub_branch = registry.get_branch_from_registry(branch=infrahub_branch_name)
        context = InfrahubContext.init(branch=infrahub_branch, account=AnonymousSession())
        workflow = get_workflow()
        for definition in check_import.changed:
            if definition.query_id is None:
                log.info(
                    f"Started no run of the check definition {definition.name!r} ({definition.reasons_label}), "
                    "because it has no query"
                )
                continue
            await workflow.submit_workflow(
                workflow=REQUEST_CHECK_DEFINITION_RUN,
                context=context,
                parameters={
                    "model": RequestCheckDefinitionRun(
                        branch=infrahub_branch_name,
                        check_definition_id=definition.definition_id,
                        repository_id=str(self.id),
                        source=CheckDefinitionRunSource.IMPORT,
                        commit=commit,
                    )
                },
            )
            log.info(
                f"Started a run of every member of the check definition {definition.name!r}: {definition.reasons_label}"
            )

    async def _start_imported_check_definition_runs(
        self, infrahub_branch_name: str, commit: str, check_import: CheckDefinitionImportResult
    ) -> None:
        """Start the runs of the check definitions an import changed, logging a failure to start them.

        Raises nothing but cancellation: an import failure in flight stays the one reported, and an import that
        saved every object does not fail.
        """
        try:
            await self.run_imported_check_definitions(
                infrahub_branch_name=infrahub_branch_name, commit=commit, check_import=check_import
            )
        except Exception:  # noqa: BLE001
            # The workflow client and the event loop can raise many types, and none may change the import outcome.
            get_run_logger().exception(
                f"Failed to start the runs of the check definitions changed by the import of branch "
                f"'{infrahub_branch_name}'"
            )

    @asynccontextmanager
    async def _import_failure_boundary(self, branch_name: str) -> AsyncGenerator[ImportProgress]:
        """Set the branch to `ERROR_IMPORT` when the import inside fails, logging the failure once.

        The failure is followed by a warning that names the import steps that completed and those that
        did not run, according to the step last set on the yielded progress.
        Connection and credential errors are re-raised unchanged, because they stop the whole sync.

        Raises:
            RepositoryConnectionError: When the remote repository is unreachable.
            RepositoryCredentialsError: When the credentials for the remote repository are invalid.
            RepositoryImportError: When anything else fails inside, recognised or not.

        """
        progress = ImportProgress()
        try:
            yield progress
        except (RepositoryConnectionError, RepositoryCredentialsError):
            await self.mark_import_failed(branch_name=branch_name)
            raise
        except Exception as exc:
            import_error = log_import_failure(identifier=self.name, branch_name=branch_name, exc=exc)
            get_run_logger().warning(progress.summary(branch_name=branch_name))
            await self.mark_import_failed(branch_name=branch_name)
            raise import_error from exc

    async def mark_import_failed(self, branch_name: str) -> None:
        """Set the branch to `ERROR_IMPORT`, logging the failure of the write instead of raising it."""
        try:
            await self._update_sync_status(branch_name=branch_name, status=RepositorySyncStatus.ERROR_IMPORT)
        except SdkError:
            # The import failure being raised is the one to report, so a failed status write must not replace it.
            get_run_logger().exception(f"Failed to set the sync status of branch '{branch_name}' to ERROR_IMPORT")

    def _build_fingerprint_composer(self, commit: str) -> FingerprintComposer:
        """Wire a fingerprint composer against the pinned commit worktree for one import."""
        return build_fingerprint_composer(repo=self.get_git_repo_worktree(identifier=commit), commit=commit)

    async def _get_graphql_query(self, branch_name: str, query: str) -> InfrahubNode:
        """Return the GraphQL query node that a definition references by its name or ID.

        Raises:
            RepositoryConfigurationError: When no GraphQL query has that name or ID.

        """
        try:
            return await self.sdk.get(kind=InfrahubKind.GRAPHQLQUERY, branch=branch_name, id=query, populate_store=True)
        except NodeNotFoundError as exc:
            raise RepositoryConfigurationError(
                identifier=self.name, message=f"GraphQL query '{query}' was not found"
            ) from exc

    async def _delete_stale_nodes(self, branch_name: str, nodes: Mapping[str, CoreNode]) -> None:
        """Delete graph nodes the repository no longer declares, keyed by name, in the order given."""
        log = get_run_logger()
        for name, node in nodes.items():
            log.info(f"{node.get_kind()} {name!r} not found locally in branch {branch_name}, deleting")
            with import_entry(f"Deleting {node.get_kind()} '{name}', removed from the repository"):
                await node.delete()

    @task(name="import-jinja2-transforms", task_run_name="Import Jinja2 transform", cache_policy=NONE)
    async def import_jinja2_transforms(
        self,
        branch_name: str,
        commit: str,
        config_file: InfrahubRepositoryConfig,
    ) -> None:
        local_transforms = await self._build_jinja2_transform_definitions(
            branch_name=branch_name, commit=commit, config_file=config_file
        )
        stale_transforms = await self._apply_jinja2_transform_definitions(
            branch_name=branch_name,
            local_transforms=local_transforms,
            fingerprint_composer=self._build_fingerprint_composer(commit=commit),
        )
        await self._delete_stale_nodes(branch_name=branch_name, nodes=stale_transforms)

    async def _build_jinja2_transform_definitions(
        self, branch_name: str, commit: str, config_file: InfrahubRepositoryConfig
    ) -> dict[str, InfrahubRepositoryJinja2]:
        """Build the desired Jinja2 transform definitions from the repository config.

        Performs no graph mutation, so it does not need to be serialized against concurrent imports.

        Raises:
            ValidationError: When an entry sets a field that the transform's kind does not have.
            RepositoryConfigurationError: When the entry template of a transform cannot be used.

        """
        log = get_run_logger()

        schema = await self.sdk.schema.get(kind=InfrahubKind.TRANSFORMJINJA2, branch=branch_name)
        worktree = self.get_worktree(identifier=commit or branch_name)

        local_transforms: dict[str, InfrahubRepositoryJinja2] = {}

        # Process the list of local Jinja2 Transforms to organize them by name
        log.info(f"Found {len(config_file.jinja2_transforms)} Jinja2 transforms in the repository")

        closure_builder = build_default_closure_builder(logger=log)

        for config_transform in config_file.jinja2_transforms:
            validate_jinja2_transform_against_schema(
                schema_manager=self.sdk.schema, schema=schema, transform=config_transform
            )
            with import_entry(_jinja2_transform_label(config_transform.name, config_transform.template_path)):
                validate_jinja2_entry_template(
                    identifier=self.name,
                    worktree_root=Path(worktree.directory),
                    template_path=config_transform.template_path_value,
                )
                closure = closure_builder.build(
                    transform_config=config_transform,
                    worktree_root=Path(worktree.directory),
                )

                transform = InfrahubRepositoryJinja2(
                    repository=str(self.id),
                    dependencies=list(closure.dependencies),
                    dependencies_complete=closure.complete,
                    **config_transform.model_dump(),
                )
            local_transforms[transform.name] = transform

        return local_transforms

    async def _apply_jinja2_transform_definitions(
        self,
        branch_name: str,
        local_transforms: dict[str, InfrahubRepositoryJinja2],
        fingerprint_composer: FingerprintComposer,
    ) -> dict[str, CoreTransformJinja2]:
        """Reconcile the desired Jinja2 transform definitions against the graph by creating and updating.

        Returns the transforms the repository no longer declares, left for the caller to delete once
        whatever references them has been reconciled.

        Mutates graph nodes whose names are globally unique, so it must run serialized against any
        concurrent import of the same repository.
        """
        log = get_run_logger()

        # Compose the fingerprint while the query reference is still the query name, so the
        # connected query's freshly-computed fingerprint can be looked up in the registry.
        transform_fingerprints = {
            transform.name: fingerprint_composer.compose_transformation(
                Jinja2TransformationFingerprintInput(
                    name=transform.name,
                    query_name=str(transform.query),
                    dependencies=tuple(transform.dependencies),
                    dependencies_complete=transform.dependencies_complete,
                    watch=transform.watch,
                    template_path=transform.template_path_value,
                )
            )
            for transform in local_transforms.values()
        }

        # Resolve each query reference to its node id now that the queries have been applied.
        for transform in local_transforms.values():
            with import_entry(_jinja2_transform_label(transform.name, transform.template_path)):
                graphql_query = await self._get_graphql_query(branch_name=branch_name, query=str(transform.query))
            transform.query = graphql_query.id

        transforms_in_graph = {
            transform.name.value: transform
            for transform in await self.sdk.filters(
                kind=CoreTransformJinja2, branch=branch_name, repository__ids=[str(self.id)]
            )
        }

        present_in_both, only_graph, only_local = compare_lists(
            list1=list(transforms_in_graph.keys()), list2=list(local_transforms.keys())
        )

        for transform_name in only_local:
            log.info(f"New Jinja2 Transform {transform_name!r} found, creating")
            local_transform = local_transforms[transform_name]
            with import_entry(_jinja2_transform_label(transform_name, local_transform.template_path)):
                await self.create_jinja2_transform(
                    branch_name=branch_name,
                    data=local_transform,
                    fingerprint=transform_fingerprints[transform_name],
                )

        for transform_name in present_in_both:
            existing_transform = transforms_in_graph[transform_name]
            local_transform = local_transforms[transform_name]
            fingerprint = transform_fingerprints[transform_name]
            unchanged = await self.compare_jinja2_transform(
                existing_transform=existing_transform, local_transform=local_transform
            )
            if not unchanged or existing_transform.fingerprint.value != fingerprint:
                log.info(f"New version of the Jinja2 Transform '{transform_name}' found, updating")
                with import_entry(_jinja2_transform_label(transform_name, local_transform.template_path)):
                    await self.update_jinja2_transform(
                        existing_transform=existing_transform,
                        local_transform=local_transform,
                        fingerprint=fingerprint,
                    )

        return {transform_name: transforms_in_graph[transform_name] for transform_name in only_graph}

    async def create_jinja2_transform(
        self, branch_name: str, data: InfrahubRepositoryJinja2, fingerprint: str | None = None
    ) -> CoreTransformJinja2:
        schema = await self.sdk.schema.get(kind=InfrahubKind.TRANSFORMJINJA2, branch=branch_name)
        payload_data = {**data.payload, "fingerprint": fingerprint}
        create_payload = self.sdk.schema.generate_payload_create(
            schema=schema, data=payload_data, source=self.id, is_protected=True
        )
        obj = await self.sdk.create(kind=CoreTransformJinja2, branch=branch_name, **create_payload)
        await obj.save()
        return obj

    @classmethod
    async def compare_jinja2_transform(
        cls, existing_transform: CoreTransformJinja2, local_transform: InfrahubRepositoryJinja2
    ) -> bool:
        if (
            existing_transform.description.value != local_transform.description
            or existing_transform.template_path.value != str(local_transform.template_path)
            or existing_transform.query.id != local_transform.query
            or existing_transform.dependencies.value != local_transform.dependencies
            or existing_transform.dependencies_complete.value != local_transform.dependencies_complete
        ):
            return False

        return True

    async def update_jinja2_transform(
        self,
        existing_transform: CoreTransformJinja2,
        local_transform: InfrahubRepositoryJinja2,
        fingerprint: str | None = None,
    ) -> None:
        if fingerprint is not None and existing_transform.fingerprint.value != fingerprint:
            existing_transform.fingerprint.value = fingerprint

        if existing_transform.description.value != local_transform.description:
            existing_transform.description.value = local_transform.description

        if existing_transform.query.id != local_transform.query:
            existing_transform.query = {"id": local_transform.query, "source": str(self.id), "is_protected": True}

        if existing_transform.template_path.value != local_transform.template_path_value:
            existing_transform.template_path.value = local_transform.template_path_value

        if existing_transform.dependencies.value != local_transform.dependencies:
            existing_transform.dependencies.value = local_transform.dependencies

        if existing_transform.dependencies_complete.value != local_transform.dependencies_complete:
            existing_transform.dependencies_complete.value = local_transform.dependencies_complete

        await existing_transform.save()

    @task(name="import-artifact-definitions", task_run_name="Import Artifact Definitions", cache_policy=NONE)
    async def import_artifact_definitions(
        self,
        branch_name: str,
        commit: str,
        config_file: InfrahubRepositoryConfig,
    ) -> None:
        local_artifact_defs = await self._build_artifact_definitions(branch_name=branch_name, config_file=config_file)
        await self._apply_artifact_definitions(
            branch_name=branch_name,
            local_artifact_defs=local_artifact_defs,
            fingerprint_composer=self._build_fingerprint_composer(commit=commit),
        )

    async def _build_artifact_definitions(
        self, branch_name: str, config_file: InfrahubRepositoryConfig
    ) -> dict[str, InfrahubRepositoryArtifactDefinitionConfig]:
        """Build the desired artifact definitions from the repository config.

        Performs no graph mutation, so it does not need to be serialized against concurrent imports.

        Raises:
            ValidationError: When an entry sets a field that the artifact definition's kind does not have.

        """
        log = get_run_logger()
        schema = await self.sdk.schema.get(kind=InfrahubKind.ARTIFACTDEFINITION, branch=branch_name)

        log.info(f"Found {len(config_file.artifact_definitions)} artifact definitions in the repository")

        return collect_artifact_definitions(
            schema_manager=self.sdk.schema, schema=schema, artifact_definitions=config_file.artifact_definitions
        )

    async def _apply_artifact_definitions(
        self,
        branch_name: str,
        local_artifact_defs: dict[str, InfrahubRepositoryArtifactDefinitionConfig],
        fingerprint_composer: FingerprintComposer,
    ) -> None:
        """Reconcile the desired artifact definitions against the graph by creating and updating.

        Mutates graph nodes whose names are globally unique, so it must run serialized against any
        concurrent import of the same repository.
        """
        log = get_run_logger()

        artifact_fingerprints = {
            artdef_name: fingerprint_composer.compose_artifact_definition(
                ArtifactDefinitionFingerprintInput(
                    name=artdef_name,
                    transformation_name=artdef.transformation,
                    parameters=artdef.parameters,
                    content_type=artdef.content_type,
                    artifact_name=artdef.artifact_name,
                    target_group_id=await self._resolve_target_group_id(
                        branch_name=branch_name, group_name=artdef.targets
                    ),
                )
            )
            for artdef_name, artdef in local_artifact_defs.items()
        }

        artifact_defs_in_graph = {
            artdef.name.value: artdef
            for artdef in await self.sdk.filters(
                kind=CoreArtifactDefinition, branch=branch_name, prefetch_relationships=True, populate_store=True
            )
        }

        present_in_both, _, only_local = compare_lists(
            list1=list(artifact_defs_in_graph.keys()), list2=list(local_artifact_defs.keys())
        )

        for artdef_name in only_local:
            log.info(f"New Artifact Definition {artdef_name!r} found, creating")
            with import_entry(_artifact_definition_label(artdef_name)):
                await self.create_artifact_definition(
                    branch_name=branch_name,
                    data=local_artifact_defs[artdef_name],
                    fingerprint=artifact_fingerprints[artdef_name],
                )

        for artdef_name in present_in_both:
            existing_artifact_definition = artifact_defs_in_graph[artdef_name]
            fingerprint = artifact_fingerprints[artdef_name]
            unchanged = await self.compare_artifact_definition(
                existing_artifact_definition=existing_artifact_definition,
                local_artifact_definition=local_artifact_defs[artdef_name],
            )
            if not unchanged or existing_artifact_definition.fingerprint.value != fingerprint:
                log.info(f"New version of the Artifact Definition '{artdef_name}' found, updating")
                with import_entry(_artifact_definition_label(artdef_name)):
                    await self.update_artifact_definition(
                        existing_artifact_definition=existing_artifact_definition,
                        local_artifact_definition=local_artifact_defs[artdef_name],
                        fingerprint=fingerprint,
                    )

    async def create_artifact_definition(
        self,
        branch_name: str,
        data: InfrahubRepositoryArtifactDefinitionConfig,
        fingerprint: str | None = None,
    ) -> InfrahubNode:
        schema = await self.sdk.schema.get(kind=InfrahubKind.ARTIFACTDEFINITION, branch=branch_name)
        payload_data = {**data.model_dump(), "fingerprint": fingerprint}
        create_payload = self.sdk.schema.generate_payload_create(
            schema=schema, data=payload_data, source=self.id, is_protected=True
        )
        obj = await self.sdk.create(kind=InfrahubKind.ARTIFACTDEFINITION, branch=branch_name, **create_payload)
        await obj.save()
        return obj

    @classmethod
    async def compare_artifact_definition(
        cls,
        existing_artifact_definition: CoreArtifactDefinition,
        local_artifact_definition: InfrahubRepositoryArtifactDefinitionConfig,
    ) -> bool:
        if (
            existing_artifact_definition.artifact_name.value != local_artifact_definition.artifact_name
            or existing_artifact_definition.parameters.value != local_artifact_definition.parameters
            or existing_artifact_definition.content_type.value != local_artifact_definition.content_type
            or existing_artifact_definition.targets.peer.name.value != local_artifact_definition.targets
            or cls._get_transformation_name(artifact_definition=existing_artifact_definition)
            != local_artifact_definition.transformation
        ):
            return False

        return True

    @staticmethod
    def _get_transformation_name(artifact_definition: CoreArtifactDefinition) -> str | None:
        if not artifact_definition.transformation.id:
            return None
        return artifact_definition.transformation.peer.name.value

    async def update_artifact_definition(
        self,
        existing_artifact_definition: CoreArtifactDefinition,
        local_artifact_definition: InfrahubRepositoryArtifactDefinitionConfig,
        fingerprint: str | None = None,
    ) -> None:
        if fingerprint is not None and existing_artifact_definition.fingerprint.value != fingerprint:
            existing_artifact_definition.fingerprint.value = fingerprint

        if existing_artifact_definition.artifact_name.value != local_artifact_definition.artifact_name:
            existing_artifact_definition.artifact_name.value = local_artifact_definition.artifact_name

        if existing_artifact_definition.parameters.value != local_artifact_definition.parameters:
            existing_artifact_definition.parameters.value = local_artifact_definition.parameters

        if existing_artifact_definition.content_type.value != local_artifact_definition.content_type:
            existing_artifact_definition.content_type.value = local_artifact_definition.content_type

        if existing_artifact_definition.targets.peer.name.value != local_artifact_definition.targets:
            existing_artifact_definition.targets = local_artifact_definition.targets

        if (
            self._get_transformation_name(artifact_definition=existing_artifact_definition)
            != local_artifact_definition.transformation
        ):
            existing_artifact_definition.transformation = {
                "id": local_artifact_definition.transformation,
                "source": str(self.id),
                "is_protected": True,
            }

        await existing_artifact_definition.save()

    async def get_repository_config(self, branch_name: str, commit: str) -> InfrahubRepositoryConfig:
        """Load and parse the repository configuration file.

        Args:
            branch_name: The name of the branch to load the config from.
            commit: The commit hash to load the config from.

        Returns:
            The parsed repository configuration.

        Raises:
            RepositoryConfigurationError: If the configuration file is missing,
                cannot be parsed as YAML, or has an invalid format.

        """
        branch_wt = self.get_worktree(identifier=commit or branch_name)
        log = get_run_logger()

        # Check for both .infrahub.yml and .infrahub.yaml, prefer .yml if both exist
        config_file_yml = branch_wt.directory / ".infrahub.yml"
        config_file_yaml = branch_wt.directory / ".infrahub.yaml"

        if config_file_yml.is_file():
            config_file = config_file_yml
            config_file_name = ".infrahub.yml"
        elif config_file_yaml.is_file():
            config_file = config_file_yaml
            config_file_name = ".infrahub.yaml"
        else:
            raise RepositoryConfigurationError(
                identifier=self.name,
                message=f"Repository '{self.name}' is missing a configuration file. "
                f"Please add a '.infrahub.yml' or '.infrahub.yaml' file to the repository root. "
                f"See https://docs.infrahub.app/git-integration/infrahub-yml for more information.",
            )

        config_file_content = config_file.read_text(encoding="utf-8")
        try:
            data = yaml.safe_load(config_file_content)
        except yaml.YAMLError as exc:
            raise RepositoryConfigurationError(
                identifier=self.name,
                message=f"Repository '{self.name}' has an invalid configuration file '{config_file_name}'. "
                f"The file could not be parsed as valid YAML: {exc}",
            ) from exc

        # Convert data to a dictionary to avoid it being `None` if the yaml file is just an empty document
        data = data or {}

        try:
            configuration = InfrahubRepositoryConfig(**data)
            log.info(f"Successfully parsed {config_file_name}")
            return configuration
        except PydanticValidationError as exc:
            raise RepositoryConfigurationError(
                identifier=self.name,
                message=f"Repository '{self.name}' has an invalid configuration file '{config_file_name}'. "
                f"The file format is not valid: {exc}",
            ) from exc

    async def import_schema_files(self, branch_name: str, commit: str, config_file: InfrahubRepositoryConfig) -> None:
        """Load the schema files listed in the repository config into the branch.

        Raises:
            RepositoryConfigurationError: When a schema path does not exist, or is a directory without a schema file.
            ValidationError: When a schema file cannot be read, is not valid, or the server rejects the schemas.

        """
        log = get_run_logger()
        branch_wt = self.get_worktree(identifier=commit or branch_name)

        schemas_data: list[SchemaFile] = []

        for schema in config_file.schemas:
            full_schema = branch_wt.directory / schema

            with import_entry(_schema_label(schema)):
                if full_schema.is_file():
                    schema_file = SchemaFile(identifier=str(schema), location=full_schema)
                    schema_file.load_content()
                    schemas_data.append(schema_file)
                elif full_schema.is_dir():
                    files = await self.find_files(
                        extension=["yaml", "yml", "json"], branch_name=branch_name, commit=commit, directory=full_schema
                    )
                    if not files:
                        raise RepositoryConfigurationError(
                            identifier=self.name, message="The directory contains no .yml, .yaml or .json file"
                        )
                    for item in files:
                        identifier = str(item.relative_to(branch_wt.directory))
                        schema_file = SchemaFile(identifier=identifier, location=item)
                        schema_file.load_content()
                        schemas_data.append(schema_file)
                else:
                    raise RepositoryConfigurationError(identifier=self.name, message="The path does not exist")

        if not schemas_data:
            # If the repository doesn't contain any schema files there is no reason to continue
            # and send an empty list to the API
            return

        for schema_file in schemas_data:
            if not schema_file.valid:
                raise ValidationError(
                    identifier=schema_file.identifier or str(self.id),
                    message=f"Unable to load the file {schema_file.identifier}, {schema_file.error_message}",
                )

        # Valid data format of content
        validation_warnings: list[SchemaValidationWarningDetail] = []
        for schema_file in schemas_data:
            result = validate_write_schema(schema=schema_file.content or {})
            validation_warnings.extend(result.warnings)
            for warning in result.warnings:
                log.warning(f"{schema_file.identifier}: {warning.message}")
            if not result.valid:
                message = (
                    f"Schema not valid, found '{len(result.errors)}' error(s) in "
                    f"{schema_file.identifier} : {'; '.join(result.messages)}"
                )
                raise ValidationError(identifier=str(self.id), message=message)

        response = await self.sdk.schema.load(
            schemas=[item.content for item in schemas_data], branch=branch_name, wait_until_converged=True
        )

        if response.errors:
            error_messages = []

            if "detail" in response.errors:
                for error in response.errors["detail"]:
                    loc_str = [str(item) for item in error["loc"][1:]]
                    error_messages.append(f"{'/'.join(loc_str)} | {error['msg']} ({error['type']})")
            elif "error" in response.errors:
                error_messages.append(f"{response.errors.get('error')}")
            else:
                error_messages.append(f"{response.errors}")

            raise ValidationError(
                identifier=str(self.id), message=f"Unable to load the schema : {', '.join(error_messages)}"
            )

        for line in schema_load_log_lines(warnings=response.warnings, validation_warnings=validation_warnings):
            log.log(line.level, line.message)

        for schema_file in schemas_data:
            log.info(f"schema '{schema_file.identifier}' loaded successfully!")

    @task(name="import-graphql-queries", task_run_name="Import GraphQL Queries", cache_policy=NONE)
    async def import_all_graphql_query(
        self, branch_name: str, commit: str, config_file: InfrahubRepositoryConfig
    ) -> None:
        """Search for all .gql file and import them as GraphQL query.

        Raises:
            Error: When rendering a configured GraphQL query template fails (from infrahub_sdk).

        """
        local_queries = await self._build_graphql_query_definitions(commit=commit, config_file=config_file)
        stale_queries = await self._apply_graphql_query_definitions(
            branch_name=branch_name,
            local_queries=local_queries,
            fingerprint_composer=self._build_fingerprint_composer(commit=commit),
            config_file=config_file,
        )
        await self._delete_stale_nodes(branch_name=branch_name, nodes=stale_queries)

    async def _build_graphql_query_definitions(
        self, commit: str, config_file: InfrahubRepositoryConfig
    ) -> dict[str, str]:
        """Render the desired GraphQL queries from the pinned commit worktree.

        Performs no graph mutation, so it does not need to be serialized against concurrent imports.

        Raises:
            Error: When rendering a configured GraphQL query template fails (from infrahub_sdk).

        """
        commit_wt = self.get_worktree(identifier=commit)

        local_queries: dict[str, str] = {}
        for query_config in config_file.queries:
            with import_entry(_graphql_query_label(query_config)):
                local_queries[query_config.name] = render_query(
                    name=query_config.name,
                    config=config_file,
                    relative_path=str(commit_wt.directory),
                )

        return local_queries

    async def _apply_graphql_query_definitions(
        self,
        branch_name: str,
        local_queries: dict[str, str],
        fingerprint_composer: FingerprintComposer,
        config_file: InfrahubRepositoryConfig,
    ) -> dict[str, CoreGraphQLQuery]:
        """Reconcile the desired GraphQL queries against the graph by creating and updating.

        Returns the queries the repository no longer declares, left for the caller to delete once
        whatever references them has been reconciled.

        Mutates graph nodes whose names are globally unique, so it must run serialized against any
        concurrent import of the same repository.
        """
        log = get_run_logger()

        # Every local query fingerprint is computed and registered so a transformation or
        # generator importing later in the same run reads the freshly-computed value, even
        # for queries whose text is unchanged and whose node is therefore not re-saved.
        query_fingerprints = {
            query_name: fingerprint_composer.compose_query(
                QueryFingerprintInput(name=query_name, query_text=query_text)
            )
            for query_name, query_text in local_queries.items()
        }

        queries_in_graph = {
            query.name.value: query
            for query in await self.sdk.filters(
                kind=CoreGraphQLQuery, branch=branch_name, repository__ids=[str(self.id)]
            )
        }

        present_in_both, only_graph, only_local = compare_lists(
            list1=list(queries_in_graph.keys()), list2=list(local_queries.keys())
        )

        for query_name in only_local:
            query = local_queries[query_name]
            log.info(f"New Graphql Query {query_name!r} found, creating")
            with import_entry(_graphql_query_label(config_file.get_query(name=query_name))):
                await self.create_graphql_query(
                    branch_name=branch_name,
                    name=query_name,
                    query_string=query,
                    fingerprint=query_fingerprints[query_name],
                )

        for query_name in present_in_both:
            local_query = local_queries[query_name]
            graph_query = queries_in_graph[query_name]
            fingerprint = query_fingerprints[query_name]
            changed = False
            if local_query != graph_query.query.value:
                log.info(f"New version of the Graphql Query {query_name!r} found, updating")
                graph_query.query.value = local_query
                changed = True
            if graph_query.fingerprint.value != fingerprint:
                graph_query.fingerprint.value = fingerprint
                changed = True
            if changed:
                with import_entry(_graphql_query_label(config_file.get_query(name=query_name))):
                    await graph_query.save()

        return {query_name: queries_in_graph[query_name] for query_name in only_graph}

    async def create_graphql_query(
        self, branch_name: str, name: str, query_string: str, fingerprint: str | None = None
    ) -> CoreGraphQLQuery:
        data = {"name": name, "query": query_string, "repository": self.id, "fingerprint": fingerprint}

        schema = await self.sdk.schema.get(kind=InfrahubKind.GRAPHQLQUERY, branch=branch_name)
        create_payload = self.sdk.schema.generate_payload_create(
            schema=schema,
            data=data,
            source=self.id,
            is_protected=True,
        )
        obj = await self.sdk.create(kind=CoreGraphQLQuery, branch=branch_name, **create_payload)
        await obj.save()
        return obj

    @task(name="import-python-check-definitions", task_run_name="Import Python Check Definitions", cache_policy=NONE)
    async def import_python_check_definitions(
        self, branch_name: str, commit: str, config_file: InfrahubRepositoryConfig
    ) -> None:
        definitions = await self._build_python_check_definitions(
            branch_name=branch_name, commit=commit, config_file=config_file
        )
        check_import = CheckDefinitionImportResult()
        await self._apply_python_check_definitions(
            branch_name=branch_name,
            definitions=definitions,
            fingerprint_composer=self._build_fingerprint_composer(commit=commit),
            result=check_import,
        )
        await self._delete_stale_nodes(branch_name=branch_name, nodes=check_import.stale)

    async def _build_python_check_definitions(
        self, branch_name: str, commit: str, config_file: InfrahubRepositoryConfig
    ) -> list[CheckDefinitionWithClosure]:
        """Build the desired check definitions by reading the pinned commit worktree.

        Each returned item pairs a check definition with its `watch` block and the dependency closure computed for it,
        because the worktree is only in scope at build time.

        Performs no graph mutation, so it does not need to be serialized against concurrent imports.

        Raises:
            ModuleNotFoundError: When a check module cannot be imported.

        """
        log = get_run_logger()

        commit_wt = self.get_worktree(identifier=commit)
        branch_wt = self.get_worktree(identifier=commit or branch_name)

        # Ensure the path for this repository is present in sys.path
        if str(self.directory_root) not in sys.path:
            sys.path.append(str(self.directory_root))

        checks: list[CheckDefinitionWithClosure] = []
        log.info(f"Found {len(config_file.check_definitions)} check definitions in the repository")
        closure_builder = build_default_closure_builder(logger=log)
        for check in config_file.check_definitions:
            log.debug(f"{self.name}, file={check.file_path}")

            with import_entry(
                _check_definition_label(check.name, check.file_path), worktree_directory=commit_wt.directory
            ):
                file_info = extract_repo_file_information(
                    full_filename=branch_wt.directory / check.file_path,
                    repo_directory=self.directory_root,
                    worktree_directory=commit_wt.directory,
                )
                module = importlib.import_module(file_info.module_name)

                information = await self.get_check_definition(
                    module=module,
                    file_path=file_info.relative_path_file,
                    check_definition=check,
                )
                closure = closure_builder.build(transform_config=check, worktree_root=Path(branch_wt.directory))
            checks.extend(
                CheckDefinitionWithClosure(information=item, watch=check.watch, closure=closure) for item in information
            )

        return checks

    async def _apply_python_check_definitions(
        self,
        branch_name: str,
        definitions: list[CheckDefinitionWithClosure],
        fingerprint_composer: FingerprintComposer,
        result: CheckDefinitionImportResult,
    ) -> None:
        """Reconcile the desired check definitions against the graph by creating and updating.

        Records in `result` each check definition as soon as it is created or changed, with the reasons, so a
        caller that catches a failure still has those already saved, and then those the repository no longer
        declares, left for the caller to delete.

        Mutates graph nodes whose names are globally unique, so it must run serialized against any
        concurrent import of the same repository.
        """
        log = get_run_logger()

        local_check_definitions = {definition.information.name: definition for definition in definitions}
        # A branch that is not rebased has an older schema without the dependency and fingerprint attributes.
        stores_fingerprints = await client_branch_has_check_instances(client=self.sdk, branch_name=branch_name)
        fingerprint_states: dict[str, CheckDefinitionFingerprintState] = {}

        for check_name, definition in local_check_definitions.items():
            check = definition.information
            with import_entry(_check_definition_label(check.name, check.file_path)):
                graphql_query = await self._get_graphql_query(branch_name=branch_name, query=str(check.query))
            check.targets = await self._resolve_check_targets(branch_name=branch_name, check=check)
            if stores_fingerprints:
                # Composed while `check.query` still holds the query name that the fingerprint registry is keyed by.
                fingerprint = fingerprint_composer.compose_check_definition(
                    CheckDefinitionFingerprintInput(
                        name=check_name,
                        query_name=str(check.query),
                        dependencies=tuple(definition.closure.dependencies),
                        dependencies_complete=definition.closure.complete,
                        watch=definition.watch,
                        parameters=check.parameters,
                        file_path=canonicalize_path(check.file_path),
                        class_name=check.class_name,
                        target_group_id=check.targets,
                        timeout=check.timeout,
                    )
                )
                fingerprint_states[check_name] = CheckDefinitionFingerprintState(
                    dependencies=list(definition.closure.dependencies),
                    dependencies_complete=definition.closure.complete,
                    fingerprint=fingerprint,
                )
            check.query = str(graphql_query.id)

        check_definition_in_graph = {
            check.name.value: check
            for check in await self.sdk.filters(
                kind=CoreCheckDefinition, branch=branch_name, repository__ids=[str(self.id)]
            )
        }

        present_in_both, only_graph, only_local = compare_lists(
            list1=list(check_definition_in_graph.keys()), list2=list(local_check_definitions.keys())
        )

        for check_name in only_local:
            log.info(f"New CheckDefinition {check_name!r} found, creating")
            local_check = local_check_definitions[check_name].information
            with import_entry(_check_definition_label(check_name, local_check.file_path)):
                created = await self.create_python_check_definition(
                    branch_name=branch_name, check=local_check, fingerprint_state=fingerprint_states.get(check_name)
                )
            result.changed.append(
                ImportedCheckDefinition(
                    definition_id=str(created.id),
                    name=check_name,
                    query_id=local_check.query,
                    reasons=(CheckDefinitionImportReason.CREATED,),
                )
            )

        for check_name in present_in_both:
            local_check = local_check_definitions[check_name].information
            existing_check = check_definition_in_graph[check_name]
            reasons = self.check_definition_changes(
                check=local_check, existing_check=existing_check, fingerprint_state=fingerprint_states.get(check_name)
            )
            if not reasons:
                continue
            log.info(f"New version of CheckDefinition {check_name!r} found, updating")
            with import_entry(_check_definition_label(check_name, local_check.file_path)):
                await self.update_python_check_definition(
                    check=local_check,
                    existing_check=existing_check,
                    fingerprint_state=fingerprint_states.get(check_name),
                )
            result.changed.append(
                ImportedCheckDefinition(
                    definition_id=str(existing_check.id),
                    name=check_name,
                    query_id=local_check.query,
                    reasons=reasons,
                )
            )

        result.stale.update({check_name: check_definition_in_graph[check_name] for check_name in only_graph})

    async def _resolve_check_targets(self, branch_name: str, check: CheckDefinitionInformation) -> str | None:
        """Resolve the target group name of a check definition to its node id, or None for a global check.

        Raises:
            RepositoryConfigurationError: If no group with the target name exists on the branch.

        """
        if not check.targets:
            return None

        group_id = await self._resolve_target_group_id(branch_name=branch_name, group_name=check.targets)
        if group_id:
            return group_id

        message = (
            f"Check definition '{check.name}' in repository '{self.name}' targets the group '{check.targets}', "
            f"but no group named '{check.targets}' exists on branch '{branch_name}'."
        )
        get_run_logger().error(message)
        raise RepositoryConfigurationError(identifier=self.name, message=message)

    @task(name="import-generator-definitions", task_run_name="Import Generator Definitions", cache_policy=NONE)
    async def import_generator_definitions(
        self, branch_name: str, commit: str, config_file: InfrahubRepositoryConfig
    ) -> None:
        definitions = await self._build_generator_definitions(
            branch_name=branch_name, commit=commit, config_file=config_file
        )
        stale_generators = await self._apply_generator_definitions(
            branch_name=branch_name,
            definitions=definitions,
            fingerprint_composer=self._build_fingerprint_composer(commit=commit),
        )
        await self._delete_stale_nodes(branch_name=branch_name, nodes=stale_generators)

    async def _build_generator_definitions(
        self, branch_name: str, commit: str, config_file: InfrahubRepositoryConfig
    ) -> list[GeneratorDefinitionWithClosure]:
        """Build the desired generator definitions by reading the pinned commit worktree.

        Each returned item pairs a generator config with the dependency closure computed for it.
        The closure is computed here because the worktree is only in scope at build time; the
        downstream apply/create/update steps consume it from the paired information object.

        Performs no graph mutation, so it does not need to be serialized against concurrent imports.
        """
        log = get_run_logger()

        commit_wt = self.get_worktree(identifier=commit)
        branch_wt = self.get_worktree(identifier=commit or branch_name)

        generators: list[GeneratorDefinitionWithClosure] = []
        log.info(f"Found {len(config_file.generator_definitions)} generator definitions in the repository")

        closure_builder = build_default_closure_builder(logger=log)

        for generator in config_file.generator_definitions:
            log.info(f"Processing generator {generator.name} ({generator.file_path})")
            with import_entry(
                _generator_definition_label(generator.name, generator.file_path),
                worktree_directory=commit_wt.directory,
            ):
                file_info = extract_repo_file_information(
                    full_filename=branch_wt.directory / generator.file_path,
                    repo_directory=self.directory_root,
                    worktree_directory=commit_wt.directory,
                )

                generator.load_class(import_root=self.directory_root, relative_path=file_info.relative_repo_path_dir)

                closure = closure_builder.build(
                    transform_config=generator,
                    worktree_root=Path(branch_wt.directory),
                )
            generators.append(GeneratorDefinitionWithClosure(config=generator, closure=closure))

        return generators

    async def _apply_generator_definitions(
        self,
        branch_name: str,
        definitions: list[GeneratorDefinitionWithClosure],
        fingerprint_composer: FingerprintComposer,
    ) -> dict[str, CoreGeneratorDefinition]:
        """Reconcile the desired generator definitions against the graph by creating and updating.

        Returns the generator definitions the repository no longer declares, left for the caller to delete.

        Mutates graph nodes whose names are globally unique, so it must run serialized against any
        concurrent import of the same repository.
        """
        log = get_run_logger()

        local_generator_definitions = {definition.config.name: definition for definition in definitions}

        # Compose fingerprints before the query/target references are resolved to node ids,
        # while the config still carries the query name used for the registry lookup.
        generator_fingerprints = {
            generator_name: fingerprint_composer.compose_generator_definition(
                GeneratorDefinitionFingerprintInput(
                    name=generator_name,
                    query_name=str(definition.config.query),
                    dependencies=tuple(definition.closure.dependencies),
                    dependencies_complete=definition.closure.complete,
                    watch=definition.config.watch,
                    parameters=definition.config.parameters,
                    file_path=canonicalize_path(str(definition.config.file_path)),
                    class_name=definition.config.class_name,
                    convert_query_response=definition.config.convert_query_response,
                    target_group_id=await self._resolve_target_group_id(
                        branch_name=branch_name, group_name=definition.config.targets
                    ),
                )
            )
            for generator_name, definition in local_generator_definitions.items()
        }

        generator_definition_in_graph = {
            generator.name.value: generator
            for generator in await self.sdk.filters(
                kind=CoreGeneratorDefinition, branch=branch_name, repository__ids=[str(self.id)]
            )
        }

        present_in_both, only_graph, only_local = compare_lists(
            list1=list(generator_definition_in_graph.keys()), list2=list(local_generator_definitions.keys())
        )

        for generator_name in only_local:
            log.info(f"New GeneratorDefinition {generator_name!r} found, creating")
            definition = local_generator_definitions[generator_name]
            with import_entry(_generator_definition_label(generator_name, definition.config.file_path)):
                await self._create_generator_definition(
                    branch_name=branch_name,
                    generator=definition.config,
                    closure=definition.closure,
                    fingerprint=generator_fingerprints[generator_name],
                )

        for generator_name in present_in_both:
            definition = local_generator_definitions[generator_name]
            existing_generator = generator_definition_in_graph[generator_name]
            fingerprint = generator_fingerprints[generator_name]
            with import_entry(_generator_definition_label(generator_name, definition.config.file_path)):
                requires_update = await self._generator_requires_update(
                    generator=definition.config,
                    existing_generator=existing_generator,
                    branch_name=branch_name,
                    closure=definition.closure,
                )
            if requires_update or existing_generator.fingerprint.value != fingerprint:
                log.info(f"New version of GeneratorDefinition {generator_name!r} found, updating")

                with import_entry(_generator_definition_label(generator_name, definition.config.file_path)):
                    await self._update_generator_definition(
                        generator=definition.config,
                        existing_generator=existing_generator,
                        closure=definition.closure,
                        fingerprint=fingerprint,
                    )

        return {generator_name: generator_definition_in_graph[generator_name] for generator_name in only_graph}

    async def _resolve_target_group_id(self, branch_name: str, group_name: str) -> str | None:
        """Resolve a target group name to its node id, or None when no group has that name."""
        targets = await self.sdk.filters(
            kind=InfrahubKind.GENERICGROUP,
            branch=branch_name,
            name__value=group_name,
            populate_store=True,
            fragment=True,
        )
        return targets[0].id if targets else None

    async def _generator_requires_update(
        self,
        generator: InfrahubGeneratorDefinitionConfig,
        existing_generator: CoreGeneratorDefinition,
        branch_name: str,
        closure: ClosureResult,
    ) -> bool:
        graphql_queries = await self.sdk.filters(
            kind=InfrahubKind.GRAPHQLQUERY, branch=branch_name, name__value=generator.query, populate_store=True
        )
        if graphql_queries:
            generator.query = graphql_queries[0].id
        targets = await self.sdk.filters(
            kind=InfrahubKind.GENERICGROUP,
            branch=branch_name,
            name__value=generator.targets,
            populate_store=True,
            fragment=True,
        )
        if targets:
            generator.targets = targets[0].id

        if (
            existing_generator.query.id != generator.query
            or existing_generator.file_path.value != str(generator.file_path)
            or existing_generator.class_name.value != generator.class_name
            or existing_generator.parameters.value != generator.parameters
            or existing_generator.convert_query_response.value != generator.convert_query_response
            or existing_generator.targets.id != generator.targets
            or existing_generator.execute_in_proposed_change.value != generator.execute_in_proposed_change
            or existing_generator.execute_after_merge.value != generator.execute_after_merge
            or existing_generator.dependencies.value != list(closure.dependencies)
            or existing_generator.dependencies_complete.value != closure.complete
        ):
            return True
        return False

    @task(name="import-python-transforms", task_run_name="Import Python Transforms", cache_policy=NONE)
    async def import_python_transforms(
        self, branch_name: str, commit: str, config_file: InfrahubRepositoryConfig
    ) -> None:
        definitions = await self._build_python_transform_definitions(
            branch_name=branch_name, commit=commit, config_file=config_file
        )
        stale_transforms = await self._apply_python_transform_definitions(
            branch_name=branch_name,
            definitions=definitions,
            fingerprint_composer=self._build_fingerprint_composer(commit=commit),
        )
        await self._delete_stale_nodes(branch_name=branch_name, nodes=stale_transforms)

    async def _build_python_transform_definitions(
        self, branch_name: str, commit: str, config_file: InfrahubRepositoryConfig
    ) -> list[TransformPythonInformation]:
        """Build the desired transform definitions by reading the pinned commit worktree.

        Performs no graph mutation, so it does not need to be serialized against concurrent imports.

        Raises:
            ModuleNotFoundError: When a transform module cannot be imported.

        """
        log = get_run_logger()
        commit_wt = self.get_worktree(identifier=commit)
        branch_wt = self.get_worktree(identifier=commit or branch_name)

        # Ensure the path for this repository is present in sys.path
        if str(self.directory_root) not in sys.path:
            sys.path.append(str(self.directory_root))

        transforms: list[TransformPythonInformation] = []
        log.info(f"Found {len(config_file.python_transforms)} Python transforms in the repository")

        closure_builder = build_default_closure_builder(logger=log)

        for transform in config_file.python_transforms:
            log.debug(f"{self.name}, file={transform.file_path}")

            with import_entry(
                _python_transform_label(transform.name, transform.file_path), worktree_directory=commit_wt.directory
            ):
                file_info = extract_repo_file_information(
                    full_filename=branch_wt.directory / transform.file_path,
                    repo_directory=self.directory_root,
                    worktree_directory=commit_wt.directory,
                )
                module = importlib.import_module(file_info.module_name)

                closure = closure_builder.build(
                    transform_config=transform,
                    worktree_root=Path(branch_wt.directory),
                )

                transforms.extend(
                    await self.get_python_transforms(
                        module=module,
                        transform=transform,
                        dependencies=list(closure.dependencies),
                        dependencies_complete=closure.complete,
                    )
                )

        return transforms

    async def _apply_python_transform_definitions(
        self,
        branch_name: str,
        definitions: list[TransformPythonInformation],
        fingerprint_composer: FingerprintComposer,
    ) -> dict[str, CoreTransformPython]:
        """Reconcile the desired transform definitions against the graph by creating and updating.

        Returns the transforms the repository no longer declares, left for the caller to delete once
        whatever references them has been reconciled.

        Mutates graph nodes whose names are globally unique, so it must run serialized against any
        concurrent import of the same repository.
        """
        log = get_run_logger()
        local_transform_definitions = {transform.name: transform for transform in definitions}

        # Compose the fingerprint while the query reference is still the query name, so the
        # connected query's freshly-computed fingerprint can be looked up in the registry.
        transform_fingerprints = {
            transform.name: fingerprint_composer.compose_transformation(
                PythonTransformationFingerprintInput(
                    name=transform.name,
                    query_name=str(transform.query),
                    dependencies=tuple(transform.dependencies),
                    dependencies_complete=transform.dependencies_complete,
                    watch=transform.watch,
                    file_path=canonicalize_path(transform.file_path),
                    class_name=transform.class_name,
                    convert_query_response=transform.convert_query_response,
                )
            )
            for transform in local_transform_definitions.values()
        }

        # Resolve each query reference to its node id now that the queries have been applied.
        for transform in local_transform_definitions.values():
            with import_entry(_python_transform_label(transform.name, transform.file_path)):
                graphql_query = await self._get_graphql_query(branch_name=branch_name, query=str(transform.query))
            transform.query = str(graphql_query.id)

        transform_definition_in_graph = {
            transform.name.value: transform
            for transform in await self.sdk.filters(
                kind=CoreTransformPython, branch=branch_name, repository__ids=[str(self.id)]
            )
        }

        present_in_both, only_graph, only_local = compare_lists(
            list1=list(transform_definition_in_graph.keys()), list2=list(local_transform_definitions.keys())
        )

        for transform_name in only_local:
            log.info(f"New TransformPython {transform_name!r} found, creating")
            local_transform = local_transform_definitions[transform_name]
            with import_entry(_python_transform_label(transform_name, local_transform.file_path)):
                await self.create_python_transform(
                    branch_name=branch_name,
                    transform=local_transform,
                    fingerprint=transform_fingerprints[transform_name],
                )

        for transform_name in present_in_both:
            existing_transform = transform_definition_in_graph[transform_name]
            local_transform = local_transform_definitions[transform_name]
            fingerprint = transform_fingerprints[transform_name]
            unchanged = await self.compare_python_transform(
                local_transform=local_transform,
                existing_transform=existing_transform,
            )
            if not unchanged or existing_transform.fingerprint.value != fingerprint:
                log.info(f"New version of TransformPython {transform_name!r} found, updating")
                with import_entry(_python_transform_label(transform_name, local_transform.file_path)):
                    await self.update_python_transform(
                        local_transform=local_transform,
                        existing_transform=existing_transform,
                        fingerprint=fingerprint,
                    )

        return {transform_name: transform_definition_in_graph[transform_name] for transform_name in only_graph}

    async def _load_yamlfile_from_disk(
        self, paths: list[Path], file_type: builtins.type[YamlFileVar], worktree_directory: Path
    ) -> list[YamlFileVar]:
        """Load the files at the given paths.

        Raises:
            ValidationError: When a file does not exist, cannot be parsed or is empty.

        """
        # The SDK reports a missing path by its absolute location inside the worktree.
        for path in paths:
            if not path.exists():
                with import_entry(_repository_path_label(path=path, worktree_directory=worktree_directory)):
                    raise ValidationError(identifier=str(path), message="The file does not exist")

        data_files = file_type.load_from_disk(paths=paths)

        for data_file in data_files:
            if not data_file.valid or not data_file.content:
                with import_entry(_repository_file_label(file=data_file, worktree_directory=worktree_directory)):
                    raise ValidationError(
                        identifier=str(data_file.location), message=data_file.error_message or "Empty file"
                    )

        return data_files

    @staticmethod
    def _object_depends_on_definitions(schema: MainSchemaTypesAPI) -> bool:
        """Whether an object of this kind references a definition created later in the import.

        Generator actions point at a generator definition that the import creates from a
        dedicated config section, so they must be reconciled after those definitions rather
        than alongside the groups the definitions target. Trigger rules are deferred as a
        whole because the action they point at is only known once the document is resolved;
        the ones bound to another action kind are deferred without needing to be.

        Other action kinds, ``CoreGroupAction`` today, only reference objects imported in the
        regular pass and stay there.
        """
        kinds = {schema.kind, *schema.inherit_from}
        return bool({InfrahubKind.GENERATORACTION, InfrahubKind.TRIGGERRULE}.intersection(kinds))

    async def _load_objects(
        self,
        paths: list[Path],
        branch: str,
        file_type: builtins.type[InfrahubFile],
        worktree_directory: Path,
        defer: bool | None = None,
    ) -> None:
        """Load one or multiple objects files into Infrahub.

        ``defer`` selects which documents to load by their reconciliation ordering: ``False``
        loads the documents that do not depend on repository-defined definitions, ``True`` loads
        the generator actions and trigger rules that may reference such a definition, and ``None``
        loads every document.

        Raises:
            ValidationError: When a file is not valid, or when a referenced schema lacks both
                ``human_friendly_id`` and ``default_filter``.

        """
        log = get_run_logger()
        files = await self._load_yamlfile_from_disk(
            paths=paths, file_type=file_type, worktree_directory=worktree_directory
        )

        selected = []
        for file in files:
            if defer is not None:
                with import_entry(_repository_file_label(file=file, worktree_directory=worktree_directory)):
                    file.validate_content()
                    schema = await self.sdk.schema.get(kind=file.spec.kind, branch=branch)
                if self._object_depends_on_definitions(schema=schema) is not defer:
                    continue
            selected.append(file)

        for file in selected:
            with import_entry(_repository_file_label(file=file, worktree_directory=worktree_directory)):
                await file.validate_format(client=self.sdk, branch=branch)
                schema = await self.sdk.schema.get(kind=file.spec.kind, branch=branch)
                if not schema.human_friendly_id and not schema.default_filter:
                    raise ValidationError(
                        identifier=str(file.location),
                        message=f"The schema of kind '{file.spec.kind}' should have a `human_friendly_id` "
                        "defined to avoid creating duplicated objects.",
                    )

        for file in selected:
            log.info(f"Loading objects defined in {file.location}")
            with import_entry(_repository_file_label(file=file, worktree_directory=worktree_directory)):
                await file.process(client=self.sdk, branch=branch)

    async def _import_file_paths(
        self,
        branch_name: str,
        commit: str,
        files_pathes: list[Path],
        object_type: RepositoryObjects,
        defer: bool | None = None,
        tracking_suffix: str = "",
    ) -> None:
        log = get_run_logger()
        branch_wt = self.get_worktree(identifier=commit or branch_name)
        file_pathes = [branch_wt.directory / file_path for file_path in files_pathes]

        try:
            # A tracking_suffix isolates a subset of the same object_type in its own group so its
            # delete_unused reconciliation does not remove members tracked by the other subset.
            # We currently assume there can't be concurrent imports, but if so, we might need to clone the client before tracking here.
            async with self.sdk.start_tracking(
                identifier=f"group-repo-{object_type.value}{tracking_suffix}-{self.id}",
                delete_unused_nodes=True,
                branch=branch_name,
                group_type="CoreRepositoryGroup",
                group_params={"content": object_type.value, "repository": str(self.id)},
            ):
                file_type = repo_object_type_to_file_type(object_type)
                await self._load_objects(
                    paths=file_pathes,
                    branch=branch_name,
                    file_type=file_type,
                    worktree_directory=branch_wt.directory,
                    defer=defer,
                )
        # The refused objects stay in the tracking group, so the next import retries them.
        except TrackingGroupCleanupError as exc:
            failures = "; ".join(f"{node_id} ({reason})" for node_id, reason in exc.failures.items())
            log.warning(
                f"Unable to delete {len(exc.failures)} {object_type.value}(s) no longer "
                f"defined in the repository: {failures}"
            )

    async def import_objects(
        self,
        branch_name: str,
        commit: str,
        config_file: InfrahubRepositoryConfig,
    ) -> None:
        await self._import_file_paths(
            branch_name=branch_name,
            commit=commit,
            files_pathes=config_file.objects,
            object_type=RepositoryObjects.OBJECT,
            defer=False,
        )
        await self._import_file_paths(
            branch_name=branch_name,
            commit=commit,
            files_pathes=config_file.menus,
            object_type=RepositoryObjects.MENU,
        )

    async def import_deferred_objects(
        self,
        branch_name: str,
        commit: str,
        config_file: InfrahubRepositoryConfig,
    ) -> None:
        """Import the objects that reference definitions created earlier in the import.

        Generator actions and trigger rules resolve mandatory relationships to definitions the
        import creates from dedicated config sections, so they are reconciled here, after those
        definitions exist, in a tracking group of their own so reconciling them does not delete
        the objects imported before the definitions.
        """
        await self._import_file_paths(
            branch_name=branch_name,
            commit=commit,
            files_pathes=config_file.objects,
            object_type=RepositoryObjects.OBJECT,
            defer=True,
            tracking_suffix="-deferred",
        )

    async def get_check_definition(
        self,
        module: types.ModuleType,
        file_path: str,
        check_definition: InfrahubCheckDefinitionConfig,
    ) -> list[CheckDefinitionInformation]:
        if check_definition.class_name not in dir(module):
            raise ModuleImportError(
                message=f"The specified class {check_definition.class_name} was not found within the module"
            )

        check_class = getattr(module, check_definition.class_name)
        return [
            CheckDefinitionInformation(
                name=check_definition.name,
                repository=str(self.id),
                class_name=check_definition.class_name,
                check_class=check_class,
                file_path=file_path,
                query=str(check_class.query),
                timeout=check_class.timeout,
                parameters=check_definition.parameters,
                targets=check_definition.targets,
            )
        ]

    async def get_python_transforms(
        self,
        module: types.ModuleType,
        transform: InfrahubPythonTransformConfig,
        dependencies: list[str],
        dependencies_complete: bool,
    ) -> list[TransformPythonInformation]:
        if transform.class_name not in dir(module):
            raise ModuleImportError(
                message=f"The specified class {transform.class_name} was not found within the module"
            )

        # The manifest-declared path is the only source for `file_path`: the dependency closure
        # and the fingerprint are both keyed on it, and a path derived from the filesystem
        # instead can resolve outside the worktree and turn absolute.
        file_path = str(transform.file_path)

        transform_class = getattr(module, transform.class_name)
        return [
            TransformPythonInformation(
                name=transform.name,
                repository=str(self.id),
                class_name=transform.class_name,
                transform_class=transform_class,
                file_path=file_path,
                query=str(transform_class.query),
                timeout=transform_class.timeout,
                convert_query_response=transform.convert_query_response,
                description=transform.description,
                watch=transform.watch,
                dependencies=dependencies,
                dependencies_complete=dependencies_complete,
            )
        ]

    async def _create_generator_definition(
        self,
        generator: InfrahubGeneratorDefinitionConfig,
        branch_name: str,
        closure: ClosureResult,
        fingerprint: str | None = None,
    ) -> InfrahubNode:
        # `watch` is an SDK-config-only field that drives closure detection; it is not a
        # graph attribute, so it must not reach the node create payload.
        data = generator.model_dump(exclude_none=True, exclude={"file_path", "watch"})
        data["file_path"] = str(generator.file_path)
        data["repository"] = self.id
        data["dependencies"] = list(closure.dependencies)
        data["dependencies_complete"] = closure.complete
        data["fingerprint"] = fingerprint

        schema = await self.sdk.schema.get(kind=InfrahubKind.GENERATORDEFINITION, branch=branch_name)

        create_payload = self.sdk.schema.generate_payload_create(
            schema=schema,
            data=data,
            source=str(self.id),
            is_protected=True,
        )
        obj = await self.sdk.create(kind=InfrahubKind.GENERATORDEFINITION, branch=branch_name, **create_payload)
        await obj.save()

        return obj

    async def _update_generator_definition(
        self,
        generator: InfrahubGeneratorDefinitionConfig,
        existing_generator: CoreGeneratorDefinition,
        closure: ClosureResult,
        fingerprint: str | None = None,
    ) -> None:
        if fingerprint is not None and existing_generator.fingerprint.value != fingerprint:
            existing_generator.fingerprint.value = fingerprint

        if existing_generator.query.id != generator.query:
            existing_generator.query = {"id": generator.query, "source": str(self.id), "is_protected": True}

        if existing_generator.class_name.value != generator.class_name:
            existing_generator.class_name.value = generator.class_name

        if existing_generator.file_path.value != str(generator.file_path):
            existing_generator.file_path.value = str(generator.file_path)

        if existing_generator.convert_query_response.value != generator.convert_query_response:
            existing_generator.convert_query_response.value = generator.convert_query_response

        if existing_generator.parameters.value != generator.parameters:
            existing_generator.parameters.value = generator.parameters

        if existing_generator.targets.id != generator.targets:
            existing_generator.targets = {"id": generator.targets, "source": str(self.id), "is_protected": True}

        if existing_generator.execute_in_proposed_change.value != generator.execute_in_proposed_change:
            existing_generator.execute_in_proposed_change.value = generator.execute_in_proposed_change

        if existing_generator.execute_after_merge.value != generator.execute_after_merge:
            existing_generator.execute_after_merge.value = generator.execute_after_merge

        if existing_generator.dependencies.value != list(closure.dependencies):
            existing_generator.dependencies.value = list(closure.dependencies)

        if existing_generator.dependencies_complete.value != closure.complete:
            existing_generator.dependencies_complete.value = closure.complete

        await existing_generator.save()

    async def create_python_check_definition(
        self,
        branch_name: str,
        check: CheckDefinitionInformation,
        fingerprint_state: CheckDefinitionFingerprintState | None = None,
    ) -> CoreCheckDefinition:
        data: dict[str, Any] = {
            "name": check.name,
            "repository": check.repository,
            "query": check.query,
            "file_path": check.file_path,
            "class_name": check.class_name,
            "timeout": check.timeout,
            "parameters": check.parameters,
        }

        if check.targets:
            data["targets"] = check.targets

        if fingerprint_state:
            data["dependencies"] = fingerprint_state.dependencies
            data["dependencies_complete"] = fingerprint_state.dependencies_complete
            data["fingerprint"] = fingerprint_state.fingerprint

        schema = await self.sdk.schema.get(kind=InfrahubKind.CHECKDEFINITION, branch=branch_name)

        create_payload = self.sdk.schema.generate_payload_create(
            schema=schema,
            data=data,
            source=self.id,
            is_protected=True,
        )
        obj = await self.sdk.create(kind=CoreCheckDefinition, branch=branch_name, data=create_payload)
        await obj.save()

        return obj

    async def update_python_check_definition(
        self,
        check: CheckDefinitionInformation,
        existing_check: CoreCheckDefinition,
        fingerprint_state: CheckDefinitionFingerprintState | None = None,
    ) -> None:
        if fingerprint_state:
            if existing_check.dependencies.value != fingerprint_state.dependencies:
                existing_check.dependencies.value = fingerprint_state.dependencies
            if existing_check.dependencies_complete.value != fingerprint_state.dependencies_complete:
                existing_check.dependencies_complete.value = fingerprint_state.dependencies_complete
            if existing_check.fingerprint.value != fingerprint_state.fingerprint:
                existing_check.fingerprint.value = fingerprint_state.fingerprint

        if existing_check.query.id != check.query:
            existing_check.query = {"id": check.query, "source": str(self.id), "is_protected": True}

        if existing_check.file_path.value != check.file_path:
            existing_check.file_path.value = check.file_path

        if existing_check.class_name.value != check.class_name:
            existing_check.class_name.value = check.class_name

        if existing_check.targets.id != check.targets:
            existing_check.targets = (
                {"id": check.targets, "source": str(self.id), "is_protected": True} if check.targets else None
            )

        if existing_check.timeout.value != check.timeout:
            existing_check.timeout.value = check.timeout

        if existing_check.parameters.value != check.parameters:
            existing_check.parameters.value = check.parameters

        await existing_check.save()

    @classmethod
    async def compare_python_check_definition(
        cls,
        check: CheckDefinitionInformation,
        existing_check: CoreCheckDefinition,
        fingerprint_state: CheckDefinitionFingerprintState | None = None,
    ) -> bool:
        """Return whether an existing check definition already matches the one read from the repository."""
        return not cls.check_definition_changes(
            check=check, existing_check=existing_check, fingerprint_state=fingerprint_state
        )

    @staticmethod
    def check_definition_changes(
        check: CheckDefinitionInformation,
        existing_check: CoreCheckDefinition,
        fingerprint_state: CheckDefinitionFingerprintState | None,
    ) -> tuple[CheckDefinitionImportReason, ...]:
        """Return why an existing check definition differs from the one read from the repository, empty when it does not.

        The dependency files and the fingerprint are compared only when `fingerprint_state` is given.
        """
        reasons: list[CheckDefinitionImportReason] = []
        if (
            existing_check.query.id != check.query
            or existing_check.file_path.value != check.file_path
            or existing_check.timeout.value != check.timeout
            or existing_check.class_name.value != check.class_name
            or existing_check.parameters.value != check.parameters
            or existing_check.targets.id != check.targets
        ):
            reasons.append(CheckDefinitionImportReason.DEFINITION_CHANGED)
        if fingerprint_state is None:
            return tuple(reasons)
        if (
            existing_check.dependencies.value != fingerprint_state.dependencies
            or existing_check.dependencies_complete.value != fingerprint_state.dependencies_complete
        ):
            reasons.append(CheckDefinitionImportReason.DEPENDENCIES_CHANGED)
        if existing_check.fingerprint.value is None:
            reasons.append(CheckDefinitionImportReason.FIRST_FINGERPRINT)
        elif existing_check.fingerprint.value != fingerprint_state.fingerprint:
            reasons.append(CheckDefinitionImportReason.FINGERPRINT_CHANGED)
        return tuple(reasons)

    async def create_python_transform(
        self, branch_name: str, transform: TransformPythonInformation, fingerprint: str | None = None
    ) -> CoreTransformPython:
        schema = await self.sdk.schema.get(kind=InfrahubKind.TRANSFORMPYTHON, branch=branch_name)
        data = {
            "name": transform.name,
            "description": transform.description,
            "repository": transform.repository,
            "query": transform.query,
            "file_path": transform.file_path,
            "class_name": transform.class_name,
            "timeout": transform.timeout,
            "convert_query_response": transform.convert_query_response,
            "dependencies": transform.dependencies,
            "dependencies_complete": transform.dependencies_complete,
            "fingerprint": fingerprint,
        }
        create_payload = self.sdk.schema.generate_payload_create(
            schema=schema,
            data=data,
            source=str(self.id),
            is_protected=True,
        )
        obj = await self.sdk.create(kind=CoreTransformPython, branch=branch_name, data=create_payload)
        await obj.save()
        return obj

    async def update_python_transform(
        self,
        existing_transform: CoreTransformPython,
        local_transform: TransformPythonInformation,
        fingerprint: str | None = None,
    ) -> None:
        if fingerprint is not None and existing_transform.fingerprint.value != fingerprint:
            existing_transform.fingerprint.value = fingerprint

        if existing_transform.description.value != local_transform.description:
            existing_transform.description.value = local_transform.description

        if existing_transform.query.id != local_transform.query:
            existing_transform.query = {"id": local_transform.query, "source": str(self.id), "is_protected": True}

        if existing_transform.file_path.value != local_transform.file_path:
            existing_transform.file_path.value = local_transform.file_path

        if existing_transform.class_name.value != local_transform.class_name:
            existing_transform.class_name.value = local_transform.class_name

        if existing_transform.timeout.value != local_transform.timeout:
            existing_transform.timeout.value = local_transform.timeout

        if existing_transform.convert_query_response.value != local_transform.convert_query_response:
            existing_transform.convert_query_response.value = local_transform.convert_query_response

        if existing_transform.dependencies.value != local_transform.dependencies:
            existing_transform.dependencies.value = local_transform.dependencies

        if existing_transform.dependencies_complete.value != local_transform.dependencies_complete:
            existing_transform.dependencies_complete.value = local_transform.dependencies_complete

        await existing_transform.save()

    @classmethod
    async def compare_python_transform(
        cls, existing_transform: CoreTransformPython, local_transform: TransformPythonInformation
    ) -> bool:
        if (
            existing_transform.description.value != local_transform.description
            or existing_transform.query.id != local_transform.query
            or existing_transform.file_path.value != local_transform.file_path
            or existing_transform.class_name.value != local_transform.class_name
            or existing_transform.timeout.value != local_transform.timeout
            or existing_transform.convert_query_response.value != local_transform.convert_query_response
            or existing_transform.dependencies.value != local_transform.dependencies
            or existing_transform.dependencies_complete.value != local_transform.dependencies_complete
        ):
            return False
        return True

    @task(name="jinja2-template-render", task_run_name="Render Jinja2 template", cache_policy=NONE)
    async def render_jinja2_template(self, commit: str, location: str, data: dict) -> str:
        """Render a Jinja2 template from the repository with ``data`` as its context.

        Callers wrap ``data`` in Prefect's ``quote()``: Prefect otherwise walks every element of a
        task argument twice before the task starts, which costs seconds on a large query response.
        The task body always receives the plain value.

        Raises:
            TransformError: When the template cannot be rendered.

        """
        log = get_run_logger()
        commit_worktree = self.get_commit_worktree(commit=commit)

        self.validate_location(commit=commit, worktree_directory=commit_worktree.directory, file_path=location)

        jinja2_template = Jinja2Template(
            template=Path(location), template_directory=Path(commit_worktree.directory), client=self.sdk
        )
        try:
            context = ExecutionContext.CORE | ExecutionContext.WORKER
            if not config.SETTINGS.security.restrict_untrusted_jinja2_filters:
                context = ExecutionContext.ALL
            jinja2_template.validate(context=context)
            return await jinja2_template.render(variables=data)
        except JinjaTemplateError as exc:
            log.error(str(exc), exc_info=True)
            raise TransformError(
                repository_name=self.name, commit=commit, location=location, message=exc.message
            ) from exc

    @task(name="python-check-execute", task_run_name="Execute Python Check", cache_policy=NONE)
    async def execute_python_check(
        self,
        branch_name: str,
        commit: str,
        location: str,
        class_name: str,
        client: InfrahubClient,
        params: dict | None = None,
        check_instance_id: str | None = None,
    ) -> InfrahubCheck:
        """Execute A Python Check stored in the repository.

        Raises:
            CheckError: When the check module cannot be loaded, the class is missing or running the check raises an unexpected exception.

        """
        log = get_run_logger()

        commit_worktree = self.get_commit_worktree(commit=commit)

        self.validate_location(commit=commit, worktree_directory=commit_worktree.directory, file_path=location)

        # Ensure the path for this repository is present in sys.path
        if str(self.directory_root) not in sys.path:
            sys.path.append(str(self.directory_root))

        try:
            file_info = extract_repo_file_information(
                full_filename=commit_worktree.directory / location,
                repo_directory=self.directory_root,
                worktree_directory=commit_worktree.directory,
            )

            module = importlib.import_module(file_info.module_name)

            check_class: type[InfrahubCheck] = getattr(module, class_name)

            check = check_class(
                root_directory=commit_worktree.directory, branch=branch_name, client=client, params=params
            )
            # Set after construction because a user check class may override __init__ with a fixed parameter list.
            check.check_instance = check_instance_id
            await check.run()

            return check

        except ModuleNotFoundError as exc:
            error_msg = "Unable to load the check file"
            log.error(error_msg)
            raise CheckError(
                repository_name=self.name, class_name=class_name, commit=commit, location=location, message=error_msg
            ) from exc

        except AttributeError as exc:
            error_msg = f"Unable to find the class {class_name}"
            log.error(error_msg)
            raise CheckError(
                repository_name=self.name, class_name=class_name, commit=commit, location=location, message=error_msg
            ) from exc

        except Exception as exc:
            log.critical(str(exc), exc_info=True)
            raise CheckError(
                repository_name=self.name, class_name=class_name, commit=commit, location=location, message=str(exc)
            ) from exc

    @task(name="python-transform-execute", task_run_name="Execute Python Transform", cache_policy=NONE)
    async def execute_python_transform(
        self,
        branch_name: str,
        commit: str,
        location: str,
        client: InfrahubClient,
        convert_query_response: bool,
        data: dict | None = None,
    ) -> Any:
        """Execute A Python Transform stored in the repository.

        Callers wrap ``data`` in Prefect's ``quote()``: Prefect otherwise walks every element of a
        task argument twice before the task starts, which costs seconds on a large query response.
        The task body always receives the plain value.

        Raises:
            ValueError: When ``location`` does not contain the expected ``module::class`` separator.
            TransformError: When the transform module cannot be loaded, the class is missing or running the transform raises an unexpected exception.

        """
        log = get_run_logger()

        if "::" not in location:
            raise ValueError("Transformation location not valid, it must contains a double colons (::)")

        file_path, class_name = location.split("::")
        commit_worktree = self.get_commit_worktree(commit=commit)

        log.debug(f"Will run Python Transform from {class_name} at {location}")

        self.validate_location(commit=commit, worktree_directory=commit_worktree.directory, file_path=file_path)

        # Ensure the path for this repository is present in sys.path
        if str(self.directory_root) not in sys.path:
            sys.path.append(str(self.directory_root))

        try:
            file_info = extract_repo_file_information(
                full_filename=commit_worktree.directory / file_path,
                repo_directory=self.directory_root,
                worktree_directory=commit_worktree.directory,
            )

            module = importlib.import_module(file_info.module_name)

            transform_class: type[InfrahubTransform] = getattr(module, class_name)

            transform = transform_class(
                root_directory=commit_worktree.directory,
                branch=branch_name,
                client=client,
                convert_query_response=convert_query_response,
                infrahub_node=InfrahubNode,
            )
            return await transform.run(data=data)
        except ModuleNotFoundError as exc:
            error_msg = f"Unable to load the transform file {location}"
            log.error(error_msg)
            raise TransformError(
                repository_name=self.name, commit=commit, location=location, message=error_msg
            ) from exc

        except AttributeError as exc:
            error_msg = f"Unable to find the class {class_name} in {location}"
            log.error(error_msg)
            raise TransformError(
                repository_name=self.name, commit=commit, location=location, message=error_msg
            ) from exc

        except Exception as exc:
            log.critical(str(exc), exc_info=True)
            raise TransformError(repository_name=self.name, commit=commit, location=location, message=str(exc)) from exc

    async def artifact_generate(
        self,
        branch_name: str,
        commit: str,
        artifact: CoreArtifact,
        target: InfrahubNode,
        definition: CoreArtifactDefinition,
        transformation: CoreTransformation,
        query: CoreGraphQLQuery,
    ) -> ArtifactGenerateResult:
        """It doesn't look like this is used anywhere today ... we should either remove it or refactor render_artifact below to use this."""
        variables = await target.extract(params=definition.parameters.value)
        response = await self.sdk.query_gql_query(
            name=query.name.value,
            variables=variables,
            update_group=True,
            subscribers=[artifact.id],
            tracker="artifact-query-graphql-data",
            branch_name=branch_name,
            timeout=transformation.timeout.value,
        )

        if transformation.typename == InfrahubKind.TRANSFORMJINJA2:
            transformation_location = transformation.template_path.value
            artifact_content = await self.render_jinja2_template.with_options(
                timeout_seconds=transformation.timeout.value
            )(commit=commit, location=transformation_location, data=quote(response))
        elif transformation.typename == InfrahubKind.TRANSFORMPYTHON:
            transformation_location = f"{transformation.file_path.value}::{transformation.class_name.value}"
            artifact_content = await self.execute_python_transform.with_options(
                timeout_seconds=transformation.timeout.value
            )(
                client=self.sdk,
                branch_name=branch_name,
                commit=commit,
                location=transformation_location,
                data=quote(response),
                convert_query_response=transformation.convert_query_response.value,
            )

        artifact_content_str = serialize_artifact_content(
            content=artifact_content,
            content_type=definition.content_type.value,
            repository_name=self.name,
            commit=commit,
            location=transformation_location,
        )

        checksum = hashlib.md5(bytes(artifact_content_str, encoding="utf-8"), usedforsecurity=False).hexdigest()

        if artifact.checksum.value == checksum:
            return ArtifactGenerateResult(
                changed=False, checksum=checksum, storage_id=artifact.storage_id.value, artifact_id=artifact.id
            )

        resp = await self.sdk.object_store.upload(content=artifact_content_str, tracker="artifact-upload-content")
        storage_id = resp["identifier"]

        artifact.checksum.value = checksum
        artifact.storage_id.value = storage_id
        artifact.status.value = ArtifactStatus.READY.value
        if artifact.name.value != definition.artifact_name.value:
            artifact.name.value = definition.artifact_name.value
        await artifact.save()

        return ArtifactGenerateResult(changed=True, checksum=checksum, storage_id=storage_id, artifact_id=artifact.id)

    async def _stored_content_matches(self, storage_id: str | None, checksum: str) -> bool:
        """Whether the object storage still holds the content recorded with this checksum.

        A missing object (404) and one the API refuses because it failed its integrity check (409) do not.

        Raises:
            httpx.HTTPStatusError: If the object cannot be read for another reason.

        """
        if not storage_id:
            return False
        try:
            content = await self.sdk.object_store.get(identifier=storage_id, tracker="artifact-verify-content")
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code not in {404, 409}:
                raise
            return False
        return hashlib.md5(bytes(content, encoding="utf-8"), usedforsecurity=False).hexdigest() == checksum

    async def render_artifact(
        self,
        artifact: CoreArtifact,
        artifact_created: bool,
        message: CheckArtifactCreate | RequestArtifactGenerate,
    ) -> ArtifactGenerateResult:
        response = await self.sdk.query_gql_query(
            name=message.query_id,
            variables=message.variables,
            update_group=True,
            subscribers=[artifact.id],
            tracker="artifact-query-graphql-data",
            branch_name=message.branch_name,
            timeout=message.timeout,
        )
        branch = registry.get_branch_from_registry(branch=message.branch_name)

        previous_checksum = artifact.checksum.value
        previous_storage_id = artifact.storage_id.value

        if message.transform_type == InfrahubKind.TRANSFORMJINJA2:
            artifact_content = await self.render_jinja2_template.with_options(timeout_seconds=message.timeout)(
                commit=message.commit, location=message.transform_location, data=quote(response)
            )
        elif message.transform_type == InfrahubKind.TRANSFORMPYTHON:
            artifact_content = await self.execute_python_transform.with_options(timeout_seconds=message.timeout)(
                client=self.sdk,
                branch_name=message.branch_name,
                commit=message.commit,
                location=message.transform_location,
                data=quote(response),
                convert_query_response=message.convert_query_response,
            )

        artifact_content_str = serialize_artifact_content(
            content=artifact_content,
            content_type=message.content_type,
            repository_name=self.name,
            commit=message.commit,
            location=message.transform_location,
        )

        checksum = hashlib.md5(bytes(artifact_content_str, encoding="utf-8"), usedforsecurity=False).hexdigest()

        # Same content: keep the stored file, unless it was asked to be checked and is missing or refused.
        if artifact.checksum.value == checksum and (
            not message.check_stored_file
            or await self._stored_content_matches(storage_id=artifact.storage_id.value, checksum=checksum)
        ):
            return ArtifactGenerateResult(
                changed=False, checksum=checksum, storage_id=artifact.storage_id.value, artifact_id=artifact.id
            )

        resp = await self.sdk.object_store.upload(content=artifact_content_str, tracker="artifact-upload-content")
        storage_id = resp["identifier"]

        artifact.content_type.value = message.content_type
        artifact.checksum.value = checksum
        artifact.storage_id.value = storage_id
        artifact.status.value = ArtifactStatus.READY.value
        if artifact.name.value != message.artifact_name:
            artifact.name.value = message.artifact_name
        await artifact.save(request_context=message.context.to_request_context())
        await record_artifact_encryption(sdk=self.sdk, artifact_id=artifact.id, branch_name=message.branch_name)

        event_class = ArtifactCreatedEvent if artifact_created else ArtifactUpdatedEvent
        event_context = message.context.to_event_context()

        event = event_class(
            node_id=artifact.id,
            target_id=message.target_id,
            target_kind=message.target_kind,
            artifact_definition_id=message.artifact_definition,
            artifact_definition_name=message.artifact_definition_name,
            meta=EventMeta.from_context(context=event_context, branch=branch),
            checksum=checksum,
            checksum_previous=previous_checksum,
            storage_id=storage_id,
            storage_id_previous=previous_storage_id,
        )

        event_service = await get_event_service()
        await event_service.send(event=event)
        return ArtifactGenerateResult(changed=True, checksum=checksum, storage_id=storage_id, artifact_id=artifact.id)


def repo_object_type_to_file_type(repo_object: RepositoryObjects) -> type[InfrahubFile]:
    match repo_object:
        case RepositoryObjects.OBJECT:
            return ObjectFile
        case RepositoryObjects.MENU:
            return MenuFile
        case _:
            raise ValueError(f"Unknown repository object type: {repo_object}")
