from __future__ import annotations

from prefect import flow

from infrahub.core.schema_change.staging.apply_failure_identifier import scan_for_stopped_staged_applies
from infrahub.services import InfrahubServices  # noqa: TC001  needed for prefect flow


@flow(
    name="staged-apply-watcher",
    flow_run_name="Detect stopped applies of staged schema changes",
    persist_result=False,
)
async def detect_stopped_staged_applies(service: InfrahubServices) -> None:
    """Flag applies of staged schema changes whose worker stopped, and keep their write blocks in sync.

    Runs on a one-minute cron, single-flighted across workers. Each tick sets every branch whose apply worker stopped to
    apply failed, and reconciles the write-block cache keys of the applies against the durable branch statuses, so the
    blocks come back after a restart or a cache flush.
    """
    async with service.database.start_session() as db:
        await scan_for_stopped_staged_applies(db=db, service=service)
