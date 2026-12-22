from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub_sdk.exceptions import NodeNotFoundError

from .models import MemberRunReason, MemberSubscriber

if TYPE_CHECKING:
    import logging
    from collections.abc import Collection

    from infrahub_sdk.node import InfrahubNode


def map_subscriber_ids_by_member(
    existing_subscribers: list[InfrahubNode],
    definition_name: str,
    log: logging.Logger | logging.LoggerAdapter,
) -> dict[str, str]:
    """Map each member id to its existing subscriber id, skipping subscribers whose object peer cannot be resolved.

    Such orphan rows can appear when a target node has been removed via a path that does not
    cascade-delete the subscriber.
    """
    subscriber_by_member: dict[str, str] = {}
    for subscriber in existing_subscribers:
        member_id = _member_id_of(subscriber=subscriber, definition_name=definition_name, log=log)
        if member_id is not None:
            subscriber_by_member[member_id] = subscriber.id
    return subscriber_by_member


def map_subscribers_by_member(
    existing_subscribers: list[InfrahubNode],
    definition_name: str,
    log: logging.Logger | logging.LoggerAdapter,
) -> dict[str, MemberSubscriber]:
    """Map each member id to its existing subscriber and whether that subscriber belongs to a group.

    A subscriber loaded without ``subscriber_of_groups`` counts as not subscribed. Subscribers whose object peer
    cannot be resolved are skipped with a warning.
    """
    subscriber_by_member: dict[str, MemberSubscriber] = {}
    for subscriber in existing_subscribers:
        member_id = _member_id_of(subscriber=subscriber, definition_name=definition_name, log=log)
        if member_id is not None:
            subscriber_by_member[member_id] = MemberSubscriber(
                subscriber_id=subscriber.id, subscribed=bool(subscriber.subscriber_of_groups.peers)
            )
    return subscriber_by_member


def _member_id_of(
    *, subscriber: InfrahubNode, definition_name: str, log: logging.Logger | logging.LoggerAdapter
) -> str | None:
    try:
        # The member id lives on the object peer; subscriber.object.id is None for some kinds.
        return subscriber.object.peer.id
    except (ValueError, NodeNotFoundError):
        log.warning(
            f"Skipping orphan subscriber {subscriber.id} for definition {definition_name}: object peer unresolvable"
        )
        return None


def member_run_reason(
    *, subscriber_id: str | None, subscribed: bool, every_member: bool, impacted_ids: Collection[str]
) -> MemberRunReason:
    """Return why a member runs, or ``NOT_IMPACTED`` when it does not.

    A member without a subscriber, or whose subscriber belongs to no query group, always runs, because
    nothing records what its last run read.
    """
    if not subscriber_id:
        return MemberRunReason.NO_CHECK_INSTANCE
    if not subscribed:
        return MemberRunReason.NO_SUBSCRIPTION
    if every_member:
        return MemberRunReason.EVERY_MEMBER
    if subscriber_id in impacted_ids:
        return MemberRunReason.IMPACTED
    return MemberRunReason.NOT_IMPACTED
