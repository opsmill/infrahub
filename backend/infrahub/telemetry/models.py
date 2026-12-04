from typing import Self

from pydantic import BaseModel, Field, model_validator

from .constants import InfrahubType, WorkflowRunState


class TelemetryContainerData(BaseModel):
    """The CPU and memory of one container of a component, shared by the processes that run in it."""

    processor_available: int | None = None
    processor_assigned: int | None = None
    memory_total: int | None = None
    memory_available: int | None = None


class TelemetryWorkerData(BaseModel):
    total: int
    active: int


class TelemetryBranchData(BaseModel):
    total: int
    active: int | None = None


class TelemetryAccountData(BaseModel):
    active: int | None = Field(default=None)
    groups: int | None = Field(default=None)


class TelemetryWorkflowRunData(BaseModel):
    """The runs of one workflow that ended in one state.

    ``state``, ``runs`` and ``run_seconds`` are all null when the run history of the workflow could not be read.
    """

    workflow: str
    state: WorkflowRunState | None = None
    runs: int | None = Field(default=None, ge=0)
    run_seconds: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def validate_all_set_or_all_null(self) -> Self:
        values = (self.state, self.runs, self.run_seconds)
        if any(value is None for value in values) and any(value is not None for value in values):
            raise ValueError("state, runs and run_seconds must be all set or all null")
        return self


class TelemetryActivity24hData(BaseModel):
    logins: int | None = Field(default=None)
    unique_logins: int | None = Field(default=None)
    checks_started: int | None = Field(default=None)
    checks_passed: int | None = Field(default=None)
    checks_failed: int | None = Field(default=None)
    artifacts_created: int | None = Field(default=None)
    artifacts_updated: int | None = Field(default=None)
    branches_created: int | None = Field(default=None)
    branches_merged: int | None = Field(default=None)
    branches_deleted: int | None = Field(default=None)
    webhooks_fired_success: int | None = Field(default=None)
    webhooks_fired_failure: int | None = Field(default=None)
    validators_started: dict[str, int | None] | None = Field(default=None)
    workflow_runs: list[TelemetryWorkflowRunData] | None = Field(default=None)


class TelemetrySchemaData(BaseModel):
    node_count: int
    generic_count: int
    last_update: str


class TelemetryDatabaseServerData(BaseModel):
    name: str
    version: str


class TelemetryDatabaseSystemInfoData(BaseModel):
    memory_total: int
    memory_available: int
    processor_available: int
    processor_assigned: int | None = Field(default=None, ge=0)
    memory_heap_max_size: str | None = None
    memory_pagecache_size: str | None = None


class TelemetryComponentData(BaseModel):
    """One component's processes, counted like the workers block, with the CPU and memory of one of its containers.

    The component's total is ``per_container`` times ``active`` divided by ``processes_per_container``.
    """

    total: int | None = None
    active: int | None = None
    processes_per_container: int | None = None
    per_container: TelemetryContainerData = Field(default_factory=TelemetryContainerData)


class TelemetryDatabaseData(BaseModel):
    database_type: str
    relationship_count: dict[str, int]
    node_count: dict[str, int | None]
    servers: list[TelemetryDatabaseServerData]
    system_info: TelemetryDatabaseSystemInfoData | None


class TelemetryWorkPoolData(BaseModel):
    name: str
    type: str
    total_workers: int
    active_workers: int


class TelemetryTaskManagerDatabaseData(BaseModel):
    type: str
    version: str | None


class TelemetryPrefectData(BaseModel):
    events: dict[str, int]
    automations: dict[str, int]
    work_pools: list[TelemetryWorkPoolData]
    database: TelemetryTaskManagerDatabaseData | None = Field(default=None)


class TelemetryLicenseData(BaseModel):
    """The license state of a deployment whose edition requires a license agreement; every value is text."""

    state: str
    accepted: str | None
    """The accepted value of the license agreement setting."""

    evaluation_starts_at: str | None
    """First instant of the evaluation, in ISO 8601."""

    evaluation_ends_at: str | None
    """First instant after the evaluation, in ISO 8601."""


class TelemetryData(BaseModel):
    deployment_id: str | None
    execution_time: float | None
    infrahub_version: str
    infrahub_type: InfrahubType
    python_version: str
    platform: str
    workers: TelemetryWorkerData
    server: TelemetryComponentData = Field(default_factory=TelemetryComponentData)
    task_workers: TelemetryComponentData = Field(default_factory=TelemetryComponentData)
    branches: TelemetryBranchData
    accounts: TelemetryAccountData = Field(default_factory=TelemetryAccountData)
    activity_24h: TelemetryActivity24hData = Field(default_factory=TelemetryActivity24hData)
    features: dict[str, int | None]
    schema_info: TelemetrySchemaData
    database: TelemetryDatabaseData
    prefect: TelemetryPrefectData
    # Left out when absent, so a deployment that requires no license agreement sends the payload it sent before.
    license: TelemetryLicenseData | None = Field(default=None, exclude_if=lambda value: value is None)
