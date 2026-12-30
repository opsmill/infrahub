from datetime import date, datetime, timedelta
from enum import StrEnum
from typing import assert_never

from pydantic import BaseModel, ConfigDict, Field

from infrahub.task_manager.settings import MAXIMUM_RETENTION, MINIMUM_RETENTION

# Counting stops here, so the count of old runs stays fast on a task history of millions of runs.
OLD_RUNS_COUNT_LIMIT = 100_000


class CleanupJobState(StrEnum):
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class CleanupRewrite(StrEnum):
    """Whether a cleanup rewrites tables after its deletes; nothing is rewritten on SQLite."""

    NEVER = "never"
    IF_FREED = "if_freed"
    """Each task history and activity log table whose live rows hold less than half of its disk space, whoever freed it."""

    @property
    def strength(self) -> int:
        """Rank of the mode, which rewrites the tables whenever a mode of a lower rank would."""
        match self:
            case CleanupRewrite.NEVER:
                strength = 0
            case CleanupRewrite.IF_FREED:
                strength = 1
            case _:
                assert_never(self)
        return strength


class CleanupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rewrite: CleanupRewrite = Field(
        default=CleanupRewrite.NEVER, description="Whether to rewrite tables after the deletes"
    )
    days_to_keep: int | None = Field(
        default=None,
        strict=True,
        ge=MINIMUM_RETENTION.days,
        le=MAXIMUM_RETENTION.days,
        description="Keep this many days of finished runs for this cleanup only",
    )
    confirm_shorter_retention: bool = Field(
        default=False, strict=True, description="Allow this cleanup to delete runs the configured retention would keep"
    )


class CleanupJob(BaseModel):
    id: str
    state: CleanupJobState
    rewrite: CleanupRewrite = Field(
        description="Whether to rewrite tables after the deletes, raised by a request for a stronger mode while it runs"
    )
    cutoff: datetime = Field(description="Runs that ended before this time are deleted")
    # Requests for the same retention can share a running job even when they arrive at different times.
    retention: timedelta | None = Field(default=None, exclude=True)
    deleted_runs: int = 0
    current_day: date | None = Field(default=None, description="Day of end times being deleted")
    size_before: int | None = Field(
        default=None,
        description="Total size in bytes of the tables a cleanup may rewrite, before the deletes, on Postgres",
    )
    size_after: int | None = Field(
        default=None, description="Total size in bytes of the tables a cleanup may rewrite, at the end, on Postgres"
    )
    rewritten: list[str] = Field(default_factory=list, description="Tables rewritten")
    mostly_live: list[str] = Field(
        default_factory=list,
        description="Tables left as they are, because their live rows hold at least half of their disk space",
    )
    not_rewritten: list[str] = Field(
        default_factory=list, description="Tables whose rewrite still waited too long for a lock after its retries"
    )
    timed_out: list[str] = Field(
        default_factory=list,
        description="Tables whose rewrite took longer than its time limit and was stopped, which leaves them as they were",
    )
    failed: list[str] = Field(
        default_factory=list,
        description="Tables whose rewrite failed with a database error, which leaves them as they were",
    )
    error: str | None = None


class TaskHistorySize(BaseModel):
    size: int | None = Field(
        description="Disk space in bytes of the task history tables with their indexes, or None on SQLite"
    )
    old_runs: int = Field(
        description="Finished top-level runs older than the task history retention, counted up to a limit"
    )
    old_runs_limit_reached: bool = Field(description="Whether more runs than `old_runs` are older than the retention")
    deletion_off_reason: str | None = Field(
        description="Why Prefect's vacuum switch keeps old task runs, or None when it turns their deletion on"
    )
