from collections.abc import Awaitable, Callable

import ujson
from prefect import Flow

from infrahub.log import get_logger
from infrahub.message_bus import RPCErrorResponse, messages
from infrahub.message_bus.operations import git, refresh, send
from infrahub.message_bus.types import MessageTTL
from infrahub.services.adapters.message_bus import InfrahubMessageBus
from infrahub.tasks.check import set_check_status

# Each handler takes a distinct InfrahubMessage subtype while the dispatch site holds only the base
# type, so the parameters cannot be pinned.
MessageHandler = Callable[..., Awaitable[None]]

COMMAND_MAP: dict[str, MessageHandler] = {
    "git.commit_log.get": git.commit_log.get,
    "git.file.get": git.file.get,
    "git.repository.connectivity": git.repository.connectivity,
    "refresh.git.clone": git.repository.clone,
    "refresh.git.fetch": git.repository.fetch,
    "refresh.git.branch_deleted": git.repository.branch_deleted,
    "refresh.registry.branches": refresh.registry.branches,
    "refresh.registry.rebased_branch": refresh.registry.rebased_branch,
    "refresh.registry.staged_schema": refresh.registry.staged_schema,
    "refresh.settings.response_delay": refresh.settings.response_delay,
    "refresh.settings.trace_sample_ratio": refresh.settings.trace_sample_ratio,
    "send.echo.request": send.echo.request,
}


async def execute_message(
    routing_key: str, message_body: bytes, message_bus: InfrahubMessageBus, skip_flow: bool = False
) -> MessageTTL | None:
    message_data = ujson.loads(message_body)
    message = messages.MESSAGE_MAP[routing_key](**message_data)
    message.set_log_data(routing_key=routing_key)
    try:
        func = COMMAND_MAP[routing_key]
        if skip_flow and isinstance(func, Flow):
            func = func.fn
        await func(message=message)
        return None
    # Message-bus boundary: any handler failure must be routed to the reply/retry/dead-letter protocol, never crash the consumer
    except Exception as exc:  # noqa: BLE001
        if message.reply_requested:
            response = RPCErrorResponse(errors=[str(exc)], initial_message=message.model_dump())
            await message_bus.reply_if_initiator_meta(message=response, initiator=message)
            return None
        if message.reached_max_retries:
            get_logger().exception("Message failed after maximum number of retries", error=exc)
            await set_check_status(message, conclusion="failure")
            return None
        message.increase_retry_count()
        await message_bus.send(message, delay=MessageTTL.FIVE, is_retry=True)
        return MessageTTL.FIVE
