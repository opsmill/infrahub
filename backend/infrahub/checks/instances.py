from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from infrahub_sdk.protocols import CoreCheckInstance

if TYPE_CHECKING:
    import logging
    from collections.abc import Collection, Sequence

    from infrahub_sdk import InfrahubClient

    from infrahub.lock import InfrahubLockRegistry

    from .members import GroupMember

CHECK_INSTANCE_LOCK_NAMESPACE = "check-instance"

_NEVER_UPDATED = datetime.min.replace(tzinfo=UTC)


@dataclass(frozen=True, kw_only=True)
class StoredCheckInstance:
    """A check instance as the store reads it."""

    instance_id: str
    definition_id: str
    member_id: str | None
    """The member the instance belongs to; None for the instance of a global check."""

    subscribed: bool
    """Whether the instance belongs to at least one query group."""

    updated_at: datetime | None


@dataclass(frozen=True, kw_only=True)
class CheckInstanceSet:
    """The check instances of one check definition on one branch."""

    kept: dict[str | None, StoredCheckInstance] = field(default_factory=dict)
    """The instance used for each member, keyed by member ID; the key None holds the instance of a global check."""

    not_kept: tuple[StoredCheckInstance, ...] = ()
    """The other instances of a member that has more than one, which a run over every member deletes."""

    def instance_id(self, member_id: str | None) -> str | None:
        """Return the ID of the instance of a member, or of a global check when member_id is None."""
        instance = self.kept.get(member_id)
        return instance.instance_id if instance else None

    @property
    def subscriber_ids_by_member(self) -> dict[str, str]:
        return {member_id: instance.instance_id for member_id, instance in self.kept.items() if member_id is not None}

    @property
    def subscribed_ids(self) -> set[str]:
        return {instance.instance_id for instance in self.kept.values() if instance.subscribed}


@dataclass(frozen=True, kw_only=True)
class CheckInstanceDefinition:
    """The fields of a check definition that its check instances depend on."""

    definition_id: str
    definition_name: str
    targeted: bool
    """Whether the definition has a target group; a global check has one instance with no member."""


def keep_one_instance_per_member(instances: Sequence[StoredCheckInstance]) -> CheckInstanceSet:
    """Keep the most recently updated instance of each member, the lowest ID breaking a tie.

    A rebase can leave a branch with its own instance and the default branch's for the same member,
    and every run must use the same one of them.
    """
    by_member: dict[str | None, list[StoredCheckInstance]] = defaultdict(list)
    for instance in instances:
        by_member[instance.member_id].append(instance)

    kept: dict[str | None, StoredCheckInstance] = {}
    not_kept: list[StoredCheckInstance] = []
    for member_id, member_instances in by_member.items():
        ordered = sorted(
            member_instances,
            key=lambda instance: (-(instance.updated_at or _NEVER_UPDATED).timestamp(), instance.instance_id),
        )
        kept[member_id] = ordered[0]
        not_kept.extend(ordered[1:])
    return CheckInstanceSet(kept=kept, not_kept=tuple(sorted(not_kept, key=lambda instance: instance.instance_id)))


class CheckInstanceStore:
    """Reads, creates and deletes the check instances of check definitions on one branch."""

    def __init__(
        self,
        *,
        client: InfrahubClient,
        branch: str,
        lock_registry: InfrahubLockRegistry,
        log: logging.Logger | logging.LoggerAdapter,
    ) -> None:
        self.client = client
        self.branch = branch
        self.lock_registry = lock_registry
        self.log = log

    async def load(self, *, definition_ids: Collection[str]) -> dict[str, CheckInstanceSet]:
        """Return the check instances of each definition, read in one request.

        A definition without check instances maps to an empty set.
        """
        if not definition_ids:
            return {}
        nodes = await self.client.filters(
            kind=CoreCheckInstance,
            definition__ids=list(definition_ids),
            include=["definition", "object", "subscriber_of_groups"],
            exclude=["name", "conclusion", "severity", "message", "last_run_at"],
            include_metadata=True,
            populate_store=False,
            branch=self.branch,
        )
        instances_by_definition: dict[str, list[StoredCheckInstance]] = {
            definition_id: [] for definition_id in definition_ids
        }
        for node in nodes:
            instance = _read_instance(node=node)
            if instance and instance.definition_id in instances_by_definition:
                instances_by_definition[instance.definition_id].append(instance)
        return {
            definition_id: keep_one_instance_per_member(instances=instances)
            for definition_id, instances in instances_by_definition.items()
        }

    async def write(
        self,
        *,
        definition: CheckInstanceDefinition,
        members: Sequence[GroupMember],
        current_member_ids: Collection[str] | None,
    ) -> CheckInstanceSet:
        """Create the missing instances of the members that run, and delete the obsolete ones in a run over every member.

        ``members`` are the members that run; a global check ignores them and gets its one instance.
        ``current_member_ids`` holds every member of the target group in a run over every member, empty
        for a global check, and is None in a run over some members, which deletes nothing.
        """
        lock = self.lock_registry.get(
            name=f"{self.branch}:{definition.definition_id}", namespace=CHECK_INSTANCE_LOCK_NAMESPACE
        )
        async with lock:
            loaded = await self.load(definition_ids=[definition.definition_id])
            instances = loaded[definition.definition_id]
            created = await self._create_missing(definition=definition, members=members, instances=instances)
            kept = {**instances.kept, **created}
            if current_member_ids is None:
                return CheckInstanceSet(kept=kept, not_kept=instances.not_kept)

            obsolete = _obsolete_instances(
                definition=definition, kept=kept, not_kept=instances.not_kept, current_member_ids=current_member_ids
            )
            await self._delete(definition=definition, obsolete=obsolete)
            deleted_ids = {instance.instance_id for instance, _ in obsolete}
            return CheckInstanceSet(
                kept={
                    member_id: instance
                    for member_id, instance in kept.items()
                    if instance.instance_id not in deleted_ids
                }
            )

    async def _create_missing(
        self, *, definition: CheckInstanceDefinition, members: Sequence[GroupMember], instances: CheckInstanceSet
    ) -> dict[str | None, StoredCheckInstance]:
        names: dict[str | None, str] = {}
        if definition.targeted:
            for member in members:
                if member.member_id not in instances.kept:
                    names[member.member_id] = f"{definition.definition_name}: {member.display_label}"
        elif None not in instances.kept:
            names[None] = definition.definition_name
        if not names:
            return {}

        nodes: dict[str | None, CoreCheckInstance] = {}
        batch = await self.client.create_batch()
        for member_id, name in names.items():
            data = {"name": name, "definition": definition.definition_id}
            if member_id is not None:
                data["object"] = member_id
            node = await self.client.create(kind=CoreCheckInstance, branch=self.branch, data=data)
            nodes[member_id] = node
            batch.add(task=node.save, node=node)
        async for _ in batch.execute():
            pass

        return {
            member_id: StoredCheckInstance(
                instance_id=node.id,
                definition_id=definition.definition_id,
                member_id=member_id,
                subscribed=False,
                updated_at=None,
            )
            for member_id, node in nodes.items()
        }

    async def _delete(
        self, *, definition: CheckInstanceDefinition, obsolete: Sequence[tuple[StoredCheckInstance, str]]
    ) -> None:
        if not obsolete:
            return
        batch = await self.client.create_batch()
        for instance, _ in obsolete:
            batch.add(task=self.client.delete, kind=CoreCheckInstance, id=instance.instance_id, branch=self.branch)
        async for _ in batch.execute():
            pass
        for instance, reason in obsolete:
            self.log.info(
                f"Deleted check instance {instance.instance_id} of {definition.definition_name} on {self.branch}: {reason}"
            )


def _read_instance(node: CoreCheckInstance) -> StoredCheckInstance | None:
    definition_id = node.definition.id
    if definition_id is None:
        return None
    metadata = node.get_node_metadata()
    updated_at = metadata.updated_at if metadata else None
    return StoredCheckInstance(
        instance_id=node.id,
        definition_id=definition_id,
        member_id=node.object.id,
        subscribed=bool(node.subscriber_of_groups.peers),
        updated_at=datetime.fromisoformat(updated_at) if updated_at else None,
    )


def _obsolete_instances(
    *,
    definition: CheckInstanceDefinition,
    kept: dict[str | None, StoredCheckInstance],
    not_kept: Sequence[StoredCheckInstance],
    current_member_ids: Collection[str],
) -> list[tuple[StoredCheckInstance, str]]:
    obsolete: list[tuple[StoredCheckInstance, str]] = []
    for member_id, instance in kept.items():
        if definition.targeted and member_id is None:
            obsolete.append((instance, "the check has a target group and the instance has no member"))
        elif not definition.targeted and member_id is not None:
            obsolete.append((instance, f"the check has no target group and the instance belongs to {member_id}"))
        elif definition.targeted and member_id not in current_member_ids:
            obsolete.append((instance, f"{member_id} is no longer a member of the target group"))
    obsolete.extend(
        (instance, f"duplicate of check instance {kept[instance.member_id].instance_id}") for instance in not_kept
    )
    return obsolete
