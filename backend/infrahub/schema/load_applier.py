from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from infrahub.cancellation import finish_despite_cancellation
from infrahub.core.schema_change.enums import SchemaChangeSource
from infrahub.core.schema_change.protocols import StagedApplyAnnouncer
from infrahub.core.timestamp import Timestamp
from infrahub.events import EventMeta
from infrahub.events.schema_action import SchemaUpdatedEvent, build_changed_elements_payload
from infrahub.events.schema_change_action import SchemaChangeAppliedEvent
from infrahub.log import get_logger
from infrahub.worker import WORKER_IDENTITY

if TYPE_CHECKING:
    from infrahub.context import InfrahubContext
    from infrahub.core.branch import Branch
    from infrahub.core.models import SchemaDiff
    from infrahub.core.registry import Registry
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema.update_coordinator import MigrationsRun
    from infrahub.core.schema_change.candidate import SchemaCandidate
    from infrahub.core.schema_change.protocols import SchemaUpdateAnnouncer
    from infrahub.services.adapters.event import InfrahubEventService

log = get_logger()


class SchemaLoadRunner(Protocol):
    async def run(
        self,
        *,
        branch: Branch,
        origin_schema: SchemaBranch,
        candidate: SchemaCandidate,
        at: Timestamp,
        user_id: str,
        source: SchemaChangeSource,
        migrations_run: MigrationsRun,
    ) -> str: ...


class SchemaHashRefresher(Protocol):
    async def refresh_schema_hash(self, branches: list[str] | None = None) -> None: ...


class SchemaUpdateNotifier:
    """Refreshes this worker's cached branch and schema hash after a schema update of a branch, and sends the event."""

    def __init__(
        self,
        *,
        branch_registry: Registry,
        schema_hash_refresher: SchemaHashRefresher,
        event_service: InfrahubEventService,
    ) -> None:
        self.branch_registry = branch_registry
        self.schema_hash_refresher = schema_hash_refresher
        self.event_service = event_service

    async def notify(self, *, branch: Branch, diff: SchemaDiff, meta: EventMeta) -> None:
        """Replace the cached branch with `branch`, refresh the schema hash of the worker, and send the schema update event.

        Args:
            branch: The branch after the update, which holds its new schema hash.
            diff: What the update changed in the schema, which the event names.
            meta: The metadata of the event, which decides whether it is the child of another event.

        """
        await self.refresh(branch=branch)
        await self.send_schema_updated(branch=branch, diff=diff, meta=meta)

    async def refresh(self, *, branch: Branch) -> None:
        """Replace the cached branch with `branch`, which holds its new schema hash, and refresh the schema hash of the worker."""
        self.branch_registry.refresh_cached_branch(branch)
        await self.schema_hash_refresher.refresh_schema_hash(branches=[branch.name])

    async def send_schema_updated(self, *, branch: Branch, diff: SchemaDiff, meta: EventMeta) -> None:
        """Send the schema update event of the branch, which names what the update changed."""
        await self.event_service.send(
            event=SchemaUpdatedEvent(
                branch_name=branch.name,
                schema_hash=branch.active_schema_hash.main,
                changed_elements=build_changed_elements_payload(diff),
                meta=meta,
            )
        )


class SchemaChangeAppliedNotifier(StagedApplyAnnouncer):
    """Refreshes this worker's cached branch and schema hash after the apply of a staged schema change, and sends the events.

    The applied event is sent first, and the schema update event as its child. An applied event that cannot be sent is
    logged, and the schema update event is still sent.
    """

    def __init__(
        self,
        *,
        schema_update_notifier: SchemaUpdateNotifier,
        event_service: InfrahubEventService,
    ) -> None:
        self.schema_update_notifier = schema_update_notifier
        self.event_service = event_service

    async def announce_applied(
        self, *, branch: Branch, schema_change_id: str, version: int, diff: SchemaDiff, context: InfrahubContext
    ) -> None:
        await self.schema_update_notifier.refresh(branch=branch)
        applied_event = SchemaChangeAppliedEvent(
            branch_name=branch.name,
            schema_change_id=schema_change_id,
            version=version,
            schema_hash=branch.active_schema_hash.main,
            meta=EventMeta.from_context(context=context.to_event_context(), branch=branch),
        )
        # The meta of the child marks the applied event as a parent, so it is built before that event is sent.
        schema_update_meta = EventMeta.from_parent(parent=applied_event)
        try:
            await self.event_service.send(event=applied_event)
        # The change is applied, so the event adapter's error must not fail the apply or stop the schema update event.
        except Exception:
            log.exception("schema_change_applied_event_not_sent", branch=branch.name, schema_change_id=schema_change_id)
        await self.schema_update_notifier.send_schema_updated(branch=branch, diff=diff, meta=schema_update_meta)


class SchemaLoadApplier:
    """Applies the schema load of a user, then refreshes this worker's cached branch and schema hash and sends the event."""

    def __init__(self, *, runner: SchemaLoadRunner, notifier: SchemaUpdateAnnouncer) -> None:
        self.runner = runner
        self.notifier = notifier

    async def apply(
        self,
        *,
        branch: Branch,
        origin_schema: SchemaBranch,
        candidate: SchemaCandidate,
        account_id: str,
        context: InfrahubContext,
        request_id: str,
        migrations_run: MigrationsRun,
    ) -> str:
        """Apply the candidate to the branch and return the schema hash of the branch after the load.

        A cancellation of the caller does not stop the load or the work after it: both run to their end, then the
        cancellation is raised, and an error that they raised is logged.

        Raises:
            CancelledError: When the caller is cancelled.

        """
        return await finish_despite_cancellation(
            self._apply(
                branch=branch,
                origin_schema=origin_schema,
                candidate=candidate,
                account_id=account_id,
                context=context,
                request_id=request_id,
                migrations_run=migrations_run,
            ),
            failure_event="The schema load failed after its request was cancelled",
            branch=branch.name,
        )

    async def _apply(
        self,
        *,
        branch: Branch,
        origin_schema: SchemaBranch,
        candidate: SchemaCandidate,
        account_id: str,
        context: InfrahubContext,
        request_id: str,
        migrations_run: MigrationsRun,
    ) -> str:
        updated_hash = await self.runner.run(
            branch=branch,
            origin_schema=origin_schema,
            candidate=candidate,
            at=Timestamp(),
            user_id=account_id,
            source=SchemaChangeSource.USER,
            migrations_run=migrations_run,
        )
        await self.notifier.notify(
            branch=branch,
            diff=candidate.validation.diff,
            meta=EventMeta(
                initiator_id=WORKER_IDENTITY,
                request_id=request_id,
                account_id=account_id,
                branch=branch,
                context=context.to_event_context(),
            ),
        )
        return updated_hash
