from infrahub.core.schema_change.staging.staged_schema_cache_registry import get_staged_schema_cache
from infrahub.log import get_logger
from infrahub.message_bus import messages
from infrahub.tasks.registry import refresh_branches
from infrahub.worker import WORKER_IDENTITY
from infrahub.workers.dependencies import get_component, get_database


async def branches(message: messages.RefreshRegistryBranches) -> None:
    if message.meta and message.meta.initiator_id == WORKER_IDENTITY:
        get_logger().info("Ignoring refresh registry refresh request originating from self", worker=WORKER_IDENTITY)
        return

    database = await get_database()
    async with database.start_session(read_only=False) as db:
        await refresh_branches(db=db)

    component = await get_component()
    await component.refresh_schema_hash()


async def rebased_branch(message: messages.RefreshRegistryRebasedBranch) -> None:
    if message.meta and message.meta.initiator_id == WORKER_IDENTITY:
        get_logger().info(
            "Ignoring refresh registry refreshed branch for request originating from self", worker=WORKER_IDENTITY
        )
        return

    database = await get_database()

    async with database.start_session(read_only=True) as db:
        await refresh_branches(db=db)

    component = await get_component()
    await component.refresh_schema_hash()


async def staged_schema(message: messages.RefreshRegistryStagedSchema) -> None:
    if message.meta and message.meta.initiator_id == WORKER_IDENTITY:
        get_logger().info(
            "Ignoring refresh of the staged schema for request originating from self", worker=WORKER_IDENTITY
        )
        return

    get_staged_schema_cache().clear(branch=message.branch)
