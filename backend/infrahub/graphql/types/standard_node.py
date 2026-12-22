from __future__ import annotations

from typing import Any

from graphene import ObjectType
from graphene.types.objecttype import ObjectTypeOptions


class InfrahubObjectTypeOptions(ObjectTypeOptions):
    model: type | None = None


class InfrahubObjectType(ObjectType):
    @classmethod
    def __init_subclass_with_meta__(
        cls,
        model: type | None = None,
        interfaces: tuple[type, ...] = (),
        _meta: InfrahubObjectTypeOptions | None = None,
        **options: Any,
    ) -> None:
        if not _meta:
            _meta = InfrahubObjectTypeOptions(cls)

        _meta.model = model

        super().__init_subclass_with_meta__(_meta=_meta, interfaces=interfaces, **options)
