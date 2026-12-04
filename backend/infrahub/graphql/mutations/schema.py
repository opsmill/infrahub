from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING, Self

from graphene import Boolean, Field, InputObjectType, Mutation, String

from infrahub import lock
from infrahub.branch.status_checker import BranchStatusChecker
from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.constants import RESTRICTED_NAMESPACES, GlobalPermissions
from infrahub.core.manager import NodeManager
from infrahub.core.merge.write_blocker import MergeWriteBlocker
from infrahub.core.schema import DropdownChoice
from infrahub.core.schema.branch_synchronizer import BranchSchemaSynchronizer
from infrahub.database import InfrahubDatabase, retry_db_transaction
from infrahub.events import EventMeta
from infrahub.events.schema_action import SchemaUpdatedEvent, build_changed_elements_payload
from infrahub.exceptions import ValidationError
from infrahub.graphql.context import apply_external_context
from infrahub.graphql.types.context import ContextInput
from infrahub.log import get_log_data, get_logger
from infrahub.permissions import define_global_permission_from_branch
from infrahub.worker import WORKER_IDENTITY

from ..types import DropdownFields

if TYPE_CHECKING:
    from collections.abc import Callable

    from graphql import GraphQLResolveInfo

    from infrahub.context import InfrahubContext
    from infrahub.core.schema import MainSchemaTypes
    from infrahub.services import InfrahubServices

    from ..initialization import GraphqlContext

log = get_logger()


def _validate_schema_permission(graphql_context: GraphqlContext) -> None:
    graphql_context.active_permissions.raise_for_permission(
        permission=define_global_permission_from_branch(
            permission=GlobalPermissions.MANAGE_SCHEMA, branch_name=graphql_context.branch.name
        )
    )


class SchemaEnumInput(InputObjectType):
    kind = String(required=True)
    attribute = String(required=True)
    enum = String(required=True)


class SchemaDropdownRemoveInput(InputObjectType):
    kind = String(required=True)
    attribute = String(required=True)
    dropdown = String(required=True)


class SchemaDropdownAddInput(SchemaDropdownRemoveInput):
    color = String(required=False)
    description = String(required=False)
    label = String(required=False)


class SchemaDropdownAdd(Mutation):
    class Arguments:
        data = SchemaDropdownAddInput(required=True)
        context = ContextInput(required=False)

    ok = Boolean()
    object = Field(DropdownFields)

    @classmethod
    @retry_db_transaction(name="schema_dropdown_add")
    async def mutate(
        cls,
        root: dict,  # noqa: ARG003
        info: GraphQLResolveInfo,
        data: SchemaDropdownAddInput,
        context: ContextInput | None = None,
    ) -> Self:
        graphql_context: GraphqlContext = info.context

        _validate_schema_permission(graphql_context=graphql_context)
        await apply_external_context(graphql_context=graphql_context, context_input=context)

        attribute = str(data.attribute)
        dropdown = str(data.dropdown)
        choice = DropdownChoice(name=dropdown, color=data.color, label=data.label, description=data.description)
        edit = partial(add_dropdown_choice, attribute=attribute, choice=choice)
        edit(graphql_context.db.schema.get(name=str(data.kind), branch=graphql_context.branch.name, duplicate=True))

        await update_registry(
            kind_name=str(data.kind),
            edit=edit,
            branch=graphql_context.branch,
            db=graphql_context.db,
            account_id=graphql_context.active_account_session.account_id,
            service=graphql_context.active_service,
            context=graphql_context.get_context(),
            schema_synchronizer=BranchSchemaSynchronizer(db=graphql_context.db, schema_manager=registry.schema),
        )

        kind = graphql_context.db.schema.get(name=str(data.kind), branch=graphql_context.branch.name, duplicate=False)
        attrib = kind.get_attribute(attribute)
        dropdown_entry = {}
        success = False

        for entry in attrib.choices:
            if entry.name == dropdown:
                dropdown_entry = {
                    "value": dropdown,
                    "color": entry.color,
                    "label": entry.label,
                    "description": entry.description,
                }
                success = True

        return cls(object=dropdown_entry, ok=success)


class SchemaDropdownRemove(Mutation):
    class Arguments:
        data = SchemaDropdownRemoveInput(required=True)
        context = ContextInput(required=False)

    ok = Boolean()

    @classmethod
    @retry_db_transaction(name="schema_dropdown_remove")
    async def mutate(
        cls,
        root: dict,  # noqa: ARG003
        info: GraphQLResolveInfo,
        data: SchemaDropdownRemoveInput,
        context: ContextInput | None = None,
    ) -> dict[str, bool]:
        graphql_context: GraphqlContext = info.context

        _validate_schema_permission(graphql_context=graphql_context)
        kind = graphql_context.db.schema.get(name=str(data.kind), branch=graphql_context.branch.name, duplicate=True)
        await apply_external_context(graphql_context=graphql_context, context_input=context)

        attribute = str(data.attribute)
        validate_kind_dropdown(kind=kind, attribute=attribute)
        dropdown = str(data.dropdown)
        nodes_with_dropdown = await NodeManager.query(
            db=graphql_context.db,
            schema=kind.kind,
            filters={f"{attribute}__value": dropdown},
            branch=graphql_context.branch,
        )
        if nodes_with_dropdown:
            raise ValidationError(f"There are still {kind.kind} objects using this dropdown")

        edit = partial(remove_dropdown_choice, attribute=attribute, dropdown=dropdown)
        edit(kind)

        await update_registry(
            kind_name=kind.kind,
            edit=edit,
            branch=graphql_context.branch,
            db=graphql_context.db,
            account_id=graphql_context.active_account_session.account_id,
            service=graphql_context.active_service,
            context=graphql_context.get_context(),
            schema_synchronizer=BranchSchemaSynchronizer(db=graphql_context.db, schema_manager=registry.schema),
        )

        return {"ok": True}


class SchemaEnumAdd(Mutation):
    class Arguments:
        data = SchemaEnumInput(required=True)
        context = ContextInput(required=False)

    ok = Boolean()

    @classmethod
    @retry_db_transaction(name="schema_dropdown_add")
    async def mutate(
        cls,
        root: dict,  # noqa: ARG003
        info: GraphQLResolveInfo,
        data: SchemaEnumInput,
        context: ContextInput | None = None,
    ) -> dict[str, bool]:
        graphql_context: GraphqlContext = info.context

        _validate_schema_permission(graphql_context=graphql_context)
        await apply_external_context(graphql_context=graphql_context, context_input=context)

        edit = partial(add_enum_value, attribute=str(data.attribute), enum=str(data.enum))
        edit(graphql_context.db.schema.get(name=str(data.kind), branch=graphql_context.branch.name, duplicate=True))

        await update_registry(
            kind_name=str(data.kind),
            edit=edit,
            branch=graphql_context.branch,
            db=graphql_context.db,
            account_id=graphql_context.active_account_session.account_id,
            service=graphql_context.active_service,
            context=graphql_context.get_context(),
            schema_synchronizer=BranchSchemaSynchronizer(db=graphql_context.db, schema_manager=registry.schema),
        )

        return {"ok": True}


class SchemaEnumRemove(Mutation):
    class Arguments:
        data = SchemaEnumInput(required=True)
        context = ContextInput(required=False)

    ok = Boolean()

    @classmethod
    @retry_db_transaction(name="schema_enum_remove")
    async def mutate(
        cls,
        root: dict,  # noqa: ARG003
        info: GraphQLResolveInfo,
        data: SchemaEnumInput,
        context: ContextInput | None = None,
    ) -> dict[str, bool]:
        graphql_context: GraphqlContext = info.context

        _validate_schema_permission(graphql_context=graphql_context)
        kind = graphql_context.db.schema.get(name=str(data.kind), branch=graphql_context.branch.name, duplicate=True)
        await apply_external_context(graphql_context=graphql_context, context_input=context)

        attribute = str(data.attribute)
        enum = str(data.enum)
        validate_kind_enum(kind=kind, attribute=attribute)
        nodes_with_enum = await NodeManager.query(
            db=graphql_context.db,
            schema=kind.kind,
            filters={f"{attribute}__value": enum},
            branch=graphql_context.branch,
        )
        if nodes_with_enum:
            raise ValidationError(f"There are still {kind.kind} objects using this enum")

        edit = partial(remove_enum_value, attribute=attribute, enum=enum)
        edit(kind)

        await update_registry(
            kind_name=kind.kind,
            edit=edit,
            branch=graphql_context.branch,
            db=graphql_context.db,
            account_id=graphql_context.active_account_session.account_id,
            service=graphql_context.active_service,
            context=graphql_context.get_context(),
            schema_synchronizer=BranchSchemaSynchronizer(db=graphql_context.db, schema_manager=registry.schema),
        )

        return {"ok": True}


def add_dropdown_choice(kind: MainSchemaTypes, attribute: str, choice: DropdownChoice) -> None:
    """Add a choice to a dropdown attribute of ``kind``.

    Raises:
        ValidationError: if the attribute cannot be changed or already has the choice.

    """
    validate_kind_dropdown(kind=kind, attribute=attribute)
    attrib = kind.get_attribute(attribute)
    if any(entry.name == choice.name for entry in attrib.choices or []):
        raise ValidationError(
            f"The dropdown value {choice.name} already exists on {kind.kind} in attribute {attribute}"
        )
    attrib.choices = [*(attrib.choices or []), choice]


def remove_dropdown_choice(kind: MainSchemaTypes, attribute: str, dropdown: str) -> None:
    """Remove a choice from a dropdown attribute of ``kind``.

    Raises:
        ValidationError: if the attribute cannot be changed, lacks the choice, or would be left without a choice.

    """
    validate_kind_dropdown(kind=kind, attribute=attribute)
    attrib = kind.get_attribute(attribute)
    choices = attrib.choices or []
    if not any(entry.name == dropdown for entry in choices):
        raise ValidationError(f"The dropdown value {dropdown} does not exists on {kind.kind} in attribute {attribute}")
    if len(choices) == 1:
        raise ValidationError(f"Unable to remove the last dropdown on {kind.kind} in attribute {attribute}")
    attrib.choices = [entry for entry in choices if entry.name != dropdown]


def add_enum_value(kind: MainSchemaTypes, attribute: str, enum: str) -> None:
    """Add a value to an enum attribute of ``kind``.

    Raises:
        ValidationError: if the attribute cannot be changed or already has the value.

    """
    validate_kind_enum(kind=kind, attribute=attribute)
    attrib = kind.get_attribute(attribute)
    values = attrib.enum or []
    if enum in values:
        raise ValidationError(f"The enum value {enum} already exists on {kind.kind} in attribute {attribute}")
    attrib.enum = [*values, enum]


def remove_enum_value(kind: MainSchemaTypes, attribute: str, enum: str) -> None:
    """Remove a value from an enum attribute of ``kind``.

    Raises:
        ValidationError: if the attribute cannot be changed, lacks the value, or would be left without a value.

    """
    validate_kind_enum(kind=kind, attribute=attribute)
    attrib = kind.get_attribute(attribute)
    values = attrib.enum or []
    if enum not in values:
        raise ValidationError(f"The enum value {enum} does not exists on {kind.kind} in attribute {attribute}")
    if len(values) == 1:
        raise ValidationError(f"Unable to remove the last enum on {kind.kind} in attribute {attribute}")
    attrib.enum = [entry for entry in values if entry != enum]


def validate_kind_dropdown(kind: MainSchemaTypes, attribute: str) -> None:
    validate_kind(kind=kind, attribute=attribute)
    matching_attribute = [attrib for attrib in kind.attributes if attrib.name == attribute]
    if matching_attribute and matching_attribute[0].kind != "Dropdown":
        raise ValidationError(f"Attribute {attribute} on {kind.kind} is not a Dropdown")


def validate_kind_enum(kind: MainSchemaTypes, attribute: str) -> None:
    validate_kind(kind=kind, attribute=attribute)
    matching_attribute = [attrib for attrib in kind.attributes if attrib.name == attribute]
    if not matching_attribute[0].enum:
        raise ValidationError(f"Attribute {attribute} on {kind.kind} is not an enum")


def validate_kind(kind: MainSchemaTypes, attribute: str) -> None:
    if kind.namespace in RESTRICTED_NAMESPACES:
        raise ValidationError(f"Operation not allowed for {kind.kind} in restricted namespace {kind.namespace}")
    if attribute not in kind.attribute_names:
        raise ValidationError(f"Attribute {attribute} does not exist on {kind.kind}")

    matching_attribute = [attrib for attrib in kind.attributes if attrib.name == attribute]

    if matching_attribute[0].inherited:
        raise ValidationError(f"Attribute {attribute} on {kind.kind} is inherited and must be changed on the generic")


async def update_registry(
    kind_name: str,
    edit: Callable[[MainSchemaTypes], None],
    db: InfrahubDatabase,
    branch: Branch,
    account_id: str,
    service: InfrahubServices,
    context: InfrahubContext,
    schema_synchronizer: BranchSchemaSynchronizer,
) -> None:
    async with lock.registry.global_schema_lock():
        # The branch may have changed while this mutation waited for the lock, so it is read again and used from here on.
        stored_branch = await Branch.get_by_name(db=db, name=branch.name)
        await BranchStatusChecker(db=db, merge_write_blocker=MergeWriteBlocker(cache=service.cache)).check(
            branch=stored_branch
        )
        # The change is evaluated and hashed against the registry, which lags a schema another process stored.
        await schema_synchronizer.synchronize(cached_branch=branch, stored_branch=stored_branch)

        branch_schema = registry.schema.get_schema_branch(name=branch.name)
        kind = branch_schema.get(name=kind_name, duplicate=True)
        edit(kind)

        # We create a copy of the existing branch schema to do some validation before loading it.
        tmp_schema = branch_schema.duplicate()

        tmp_schema.set(name=kind.kind, schema=kind)
        tmp_schema.process(default_branch_schema=registry.schema.get_schema_branch(name=registry.default_branch))

        diff = tmp_schema.diff(branch_schema)

        if diff.all:
            log.info(f"Schema has diff, will need to be updated {diff.all}", branch=branch.name)
            async with db.start_transaction() as dbt:
                await registry.schema.update_schema_branch(
                    schema=tmp_schema, db=dbt, branch=branch.name, limit=diff.all, update_db=True, user_id=account_id
                )
                stored_branch.update_schema_hash()
                log.info("Schema has been updated", branch=branch.name, hash=stored_branch.active_schema_hash.main)
                await stored_branch.save(db=dbt, user_id=account_id)
            registry.refresh_cached_branch(stored_branch)

            await service.component.refresh_schema_hash(branches=[branch.name])

            log_data = get_log_data()
            request_id = log_data.get("request_id", "")
            event = SchemaUpdatedEvent(
                branch_name=branch.name,
                schema_hash=stored_branch.active_schema_hash.main,
                changed_elements=build_changed_elements_payload(diff),
                meta=EventMeta(
                    initiator_id=WORKER_IDENTITY,
                    request_id=request_id,
                    account_id=account_id,
                    branch=stored_branch,
                    context=context.to_event_context(),
                ),
            )
            await service.event.send(event=event)
