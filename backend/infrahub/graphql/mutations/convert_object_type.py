from datetime import UTC, datetime
from functools import partial
from typing import TYPE_CHECKING, Any, Self

from graphene import Boolean, InputObjectType, Mutation, String
from graphene.types.generic import GenericScalar
from graphql import GraphQLResolveInfo
from infrahub_sdk.convert_object_type import ConversionFieldInput

from infrahub import lock
from infrahub.core import registry
from infrahub.core.constants.infrahubkind import READONLYREPOSITORY, REPOSITORY
from infrahub.core.convert_object_type.object_conversion import convert_and_validate_object_type
from infrahub.core.convert_object_type.repository_conversion import convert_repository_type
from infrahub.core.convert_object_type.schema_mapping import get_schema_mapping
from infrahub.core.manager import NodeManager
from infrahub.exceptions import ValidationError
from infrahub.git.writeback.store import WritebackIntentStore
from infrahub.repositories.create_repository import RepositoryFinalizer

from .main import check_create, check_delete

if TYPE_CHECKING:
    from infrahub.core.attribute import BaseAttribute
    from infrahub.graphql.initialization import GraphqlContext


class ConvertObjectTypeInput(InputObjectType):
    node_id = String(required=True)
    target_kind = String(required=True)
    fields_mapping = GenericScalar(required=True)  # keys are destination attributes/relationships names.


class ConvertObjectType(Mutation):
    class Arguments:
        data = ConvertObjectTypeInput(required=True)

    ok = Boolean()
    node = GenericScalar()

    @classmethod
    async def mutate(
        cls,
        root: dict,  # noqa: ARG003
        info: GraphQLResolveInfo,
        data: ConvertObjectTypeInput,
    ) -> Self:
        """Convert an input node to a given compatible kind.

        Raises:
            NodeNotFoundError: When no node matches the given `node_id`.
            ValidationError: When the fields mapping is malformed or when an attribute originates from a profile.

        """
        graphql_context: GraphqlContext = info.context

        node_to_convert = await NodeManager.get_one(
            id=str(data.node_id), db=graphql_context.db, branch=graphql_context.branch, raise_on_error=True
        )

        source_schema = registry.get_node_schema(name=node_to_convert.get_kind(), branch=graphql_context.branch)
        target_schema = registry.get_node_schema(name=str(data.target_kind), branch=graphql_context.branch)

        fields_mapping: dict[str, ConversionFieldInput] = {}
        if not isinstance(data.fields_mapping, dict):
            raise ValidationError(
                input_value=f"Expected `fields_mapping` to be a `dict`, got {type(data.fields_mapping)}"
            )

        for field_name, input_for_dest_field_str in data.fields_mapping.items():
            fields_mapping[field_name] = ConversionFieldInput(**input_for_dest_field_str)

        node_to_convert = await NodeManager.get_one(
            id=str(data.node_id), db=graphql_context.db, branch=graphql_context.branch, raise_on_error=True
        )
        for attribute_name in source_schema.attribute_names:
            attribute: BaseAttribute = getattr(node_to_convert, attribute_name)
            if attribute.is_from_profile:
                raise ValidationError(
                    input_value=f"The attribute '{attribute_name}' is from a profile, converting objects that use profiles is not yet supported."
                )

        # Complete fields mapping with auto-mapping.
        mapping = get_schema_mapping(source_schema=source_schema, target_schema=target_schema)
        for field_name, mapping_value in mapping.items():
            if mapping_value.source_field_name is not None and field_name not in fields_mapping:
                fields_mapping[field_name] = ConversionFieldInput(source_field=mapping_value.source_field_name)

        # The fields that the auto-mapping adds are not in the change set, because the user did not send them.
        before_delete = check_delete(
            branch=graphql_context.branch, permissions=graphql_context.permissions, requested=node_to_convert
        )
        change_check = check_create(
            branch=graphql_context.branch, permissions=graphql_context.permissions, fields=set(data.fields_mapping)
        )

        if target_schema.kind in {REPOSITORY, READONLYREPOSITORY}:
            new_node = await convert_repository_type(
                repository=node_to_convert,  # type: ignore[arg-type]
                target_schema=target_schema,
                mapping=fields_mapping,
                branch=graphql_context.branch,
                db=graphql_context.db,
                repository_post_creator=RepositoryFinalizer(
                    account_session=graphql_context.active_account_session,
                    services=graphql_context.active_service,
                    context=graphql_context.get_context(),
                ),
                delivery_state=WritebackIntentStore(
                    db=graphql_context.db,
                    lock_registry=lock.registry,
                    default_branch=registry.get_branch_from_registry(branch=registry.default_branch),
                    clock=partial(datetime.now, tz=UTC),
                ),
                user_id=graphql_context.assigned_user_id,
                before_delete=before_delete,
                change_check=change_check,
            )
        else:
            new_node = await convert_and_validate_object_type(
                node=node_to_convert,
                target_schema=target_schema,
                mapping=fields_mapping,
                branch=graphql_context.branch,
                db=graphql_context.db,
                user_id=graphql_context.assigned_user_id,
                before_delete=before_delete,
                change_check=change_check,
            )

        dict_node = await new_node.to_graphql(db=graphql_context.db, fields={})
        result: dict[str, Any] = {"ok": True, "node": dict_node}

        return cls(**result)
