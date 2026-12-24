from collections.abc import Collection
from typing import TYPE_CHECKING, Any, Self

from graphene import InputObjectType, Mutation
from graphql import GraphQLResolveInfo, GraphQLSyntaxError

from infrahub.core.branch import Branch
from infrahub.core.node import Node
from infrahub.core.schema import NodeSchema
from infrahub.database import InfrahubDatabase
from infrahub.exceptions import ValidationError
from infrahub.graphql.analyzer import InfrahubGraphQLQueryAnalyzer
from infrahub.graphql.mutations.main import InfrahubMutationMixin

from .main import InfrahubMutationOptions

if TYPE_CHECKING:
    from infrahub.graphql.initialization import GraphqlContext


class InfrahubGraphQLQueryMutation(InfrahubMutationMixin, Mutation):
    @classmethod
    def change_check_gets_every_write(cls) -> bool:
        return False

    @classmethod
    def __init_subclass_with_meta__(
        cls, schema: NodeSchema, _meta: Any | None = None, **options: dict[str, Any]
    ) -> None:
        # Make sure schema is a valid NodeSchema Node Class
        if not isinstance(schema, NodeSchema):
            raise ValueError(f"You need to pass a valid NodeSchema in '{cls.__name__}.Meta', received '{schema}'")

        if not _meta:
            _meta = InfrahubMutationOptions(cls)
        _meta.schema = schema

        super().__init_subclass_with_meta__(_meta=_meta, **options)

    @classmethod
    async def extract_query_info(
        cls, info: GraphQLResolveInfo, data: InputObjectType, branch: Branch, db: InfrahubDatabase
    ) -> dict[str, Any]:
        query_value = data.get("query", {}).get("value", None)
        if query_value is None:
            return {}

        query_info = {}
        schema_branch = db.schema.get_schema_branch(name=branch.name)

        try:
            analyzer = InfrahubGraphQLQueryAnalyzer(
                query=query_value, schema=info.schema, branch=branch, schema_branch=schema_branch
            )
        except GraphQLSyntaxError as exc:
            raise ValidationError(input_value=f"Query is not valid, {exc.message}") from exc

        valid, errors = analyzer.is_valid
        if not valid:
            raise ValidationError(input_value=f"Query is not valid, {errors!s}")

        query_info["models"] = {"value": analyzer.query_report.impacted_models}
        query_info["depth"] = {"value": await analyzer.calculate_depth()}
        query_info["height"] = {"value": await analyzer.calculate_height()}
        query_info["operations"] = {
            "value": sorted([operation.operation_type.value for operation in analyzer.operations])
        }
        query_info["variables"] = {"value": [variable.model_dump() for variable in analyzer.variables]}

        return query_info

    @classmethod
    async def mutate_create(
        cls,
        info: GraphQLResolveInfo,
        data: InputObjectType,
        branch: Branch,
        database: InfrahubDatabase | None = None,  # noqa: ARG003
        override_data: dict[str, Any] | None = None,
    ) -> tuple[Node, Self]:
        graphql_context: GraphqlContext = info.context

        query_info = await cls.extract_query_info(
            info=info, data=data, branch=graphql_context.branch, db=graphql_context.db
        )

        obj, result = await super().mutate_create(
            info=info, data=data, branch=branch, override_data=query_info | (override_data or {})
        )

        return obj, result

    @classmethod
    async def _call_mutate_update(
        cls,
        info: GraphQLResolveInfo,
        data: InputObjectType,
        branch: Branch,
        db: InfrahubDatabase,
        obj: Node,
        skip_uniqueness_check: bool = False,
        sent_fields: Collection[str] | None = None,
    ) -> tuple[Node, Self]:
        # The analysis goes into a copy, so that `data` keeps only what the user sent, also at a retry.
        update_data = type(data)(data)
        update_data.update(await cls.extract_query_info(info=info, data=data, branch=branch, db=db))

        return await super()._call_mutate_update(
            info=info,
            data=update_data,
            branch=branch,
            db=db,
            obj=obj,
            skip_uniqueness_check=skip_uniqueness_check,
            sent_fields=set(data.keys()) if sent_fields is None else sent_fields,
        )
