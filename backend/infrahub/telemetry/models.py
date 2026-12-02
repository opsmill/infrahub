from typing import Self

from pydantic import BaseModel, Field, model_validator

from .constants import InfrahubType, WorkflowRunState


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


class TelemetryPrefectData(BaseModel):
    events: dict[str, int]
    automations: dict[str, int]
    work_pools: list[TelemetryWorkPoolData]


class TelemetryData(BaseModel):
    deployment_id: str | None
    execution_time: float | None
    infrahub_version: str
    infrahub_type: InfrahubType
    python_version: str
    platform: str
    workers: TelemetryWorkerData
    branches: TelemetryBranchData
    accounts: TelemetryAccountData = Field(default_factory=TelemetryAccountData)
    activity_24h: TelemetryActivity24hData = Field(default_factory=TelemetryActivity24hData)
    features: dict[str, int | None]
    schema_info: TelemetrySchemaData
    database: TelemetryDatabaseData
    prefect: TelemetryPrefectData
