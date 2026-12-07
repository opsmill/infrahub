from __future__ import annotations

from contextlib import nullcontext
from typing import TYPE_CHECKING

from infrahub import lock
from infrahub.core.constants import SYSTEM_USER_ID, InfrahubKind, RepositoryDeliveryStatus
from infrahub.core.convert_object_type.object_conversion import (
    convert_object_type,
    validate_conversion,
)
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.protocols import CoreReadOnlyRepository, CoreRepository, CoreRepositoryValidator, CoreUserValidator
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import DeliveryPendingError, ValidationError
from infrahub.message_bus.messages import RefreshRegistryBranches
from infrahub.workers.dependencies import get_message_bus

if TYPE_CHECKING:
    from infrahub_sdk.convert_object_type import ConversionFieldInput

    from infrahub.core.branch import Branch
    from infrahub.core.manager import BeforeDelete
    from infrahub.core.node.create import AfterSave
    from infrahub.core.schema import NodeSchema
    from infrahub.database import InfrahubDatabase
    from infrahub.git.writeback.ports import DeliveryStatePort
    from infrahub.repositories.create_repository import RepositoryFinalizer


async def convert_repository_type(
    repository: CoreRepository | CoreReadOnlyRepository,
    target_schema: NodeSchema,
    mapping: dict[str, ConversionFieldInput],
    branch: Branch,
    db: InfrahubDatabase,
    repository_post_creator: RepositoryFinalizer,
    delivery_state: DeliveryStatePort,
    user_id: str = SYSTEM_USER_ID,
    before_delete: BeforeDelete | None = None,
    change_check: AfterSave | None = None,
) -> Node:
    """Delete the node and return the new created one. If creation fails, the node is not deleted, and raise an error.

    An extra check is performed on input node peers relationships to make sure they are still valid.
    `user_id` is the user of the write of the owner states that the new repository takes. `before_delete` runs with
    the repository before it is deleted, and `change_check` runs after the new repository and its owner states are
    saved, both in the transaction of the conversion.

    Raises:
        ValidationError: The mapping sets a read-only attribute of the target kind.
        DeliveryPendingError: The repository has pending pushes or held regeneration, which the deletion of the
            node would drop.
        DeliveryStateUnavailableError: The lock of the delivery state is not acquired in time.

    """
    read_only_inputs = sorted(
        name
        for name, field_input in mapping.items()
        if (field_input.source_field is not None or field_input.data is not None)
        and (attribute := target_schema.get_attribute_or_none(name=name)) is not None
        and attribute.read_only
    )
    if read_only_inputs:
        raise ValidationError(
            input_value=(
                f"A conversion to {target_schema.kind} cannot set the read-only attributes "
                f"{', '.join(read_only_inputs)}."
            )
        )

    repo_name = repository.name.value
    has_delivery_state = repository.get_kind() == InfrahubKind.REPOSITORY
    async with lock.registry.get(name=repo_name, namespace="repository"):
        # The state lock spans the check and the deletion, so no merge is queued between them.
        async with delivery_state.locked(repository_id=repository.id) if has_delivery_state else nullcontext():
            if has_delivery_state:
                delivery = await delivery_state.read(repository_id=repository.id)
                if delivery.status != RepositoryDeliveryStatus.NONE:
                    raise DeliveryPendingError(repository_name=repo_name)
                if not delivery.held.is_empty:
                    raise DeliveryPendingError(repository_name=repo_name, regeneration_held=True)

            async with db.start_transaction() as dbt:
                timestamp_before_conversion = Timestamp()

                # Fetch validators before deleting the repository otherwise validator-repository would no longer exist
                user_validators = await NodeManager.query(
                    db=dbt,
                    schema=CoreUserValidator,
                    prefetch_relationships=True,
                    filters={"repository__id": repository.id},
                )
                repository_validators = await NodeManager.query(
                    db=dbt,
                    schema=CoreRepositoryValidator,
                    prefetch_relationships=True,
                    filters={"repository__id": repository.id},
                )
                new_repository = await convert_object_type(
                    node=repository,  # type: ignore[arg-type]
                    target_schema=target_schema,
                    mapping=mapping,
                    branch=branch,
                    db=dbt,
                    user_id=user_id,
                    before_delete=before_delete,
                    change_check=change_check,
                )

                for user_validator in user_validators:
                    await user_validator.repository.update(db=dbt, data=new_repository)
                    await user_validator.repository.save(db=dbt)

                for repository_validator in repository_validators:
                    await repository_validator.repository.update(db=dbt, data=new_repository)
                    await repository_validator.repository.save(db=dbt)

                await validate_conversion(
                    deleted_node=repository,  # type: ignore[arg-type]
                    branch=branch,
                    db=dbt,
                    timestamp_before_conversion=timestamp_before_conversion,
                )

        # Refresh outside the transaction otherwise other workers would pull outdated branch objects.
        message_bus = await get_message_bus()
        await message_bus.send(RefreshRegistryBranches())

        # Following call involve a potential update of `commit` value of the newly created repository
        # that would be done from another database connection so it can't be performed within above transaction.
        # Also note since the conversion can only be performed on main branch here, it is fine that we do it
        # after having updating other branches status to NEEDS_REBASE.
        await repository_post_creator.post_create(
            branch=branch,
            obj=new_repository,  # type: ignore[arg-type]
            db=db,
            delete_on_connectivity_failure=False,
        )

        # Delete the RepositoryGroup associated with the old repository, as a new one was created for the new repository.
        repository_groups = (await repository.groups_objects.get_peers(db=db, peer_type=Node)).values()
        for repository_group in repository_groups:
            await NodeManager.delete(db=db, branch=branch, nodes=[repository_group], cascade_delete=False)

    return new_repository
