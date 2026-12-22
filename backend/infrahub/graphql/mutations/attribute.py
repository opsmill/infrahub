from typing import Any

from graphene import BigInt, Boolean, InputObjectType, Int, List, NonNull, String
from graphene.types.generic import GenericScalar

from infrahub.core import registry
from infrahub.graphql.constants import (
    IS_PROTECTED_INPUT_DEPRECATION_REASON,
    OWNER_DEPRECATION_REASON,
    SOURCE_DEPRECATION_REASON,
)
from infrahub.graphql.types.attribute import GenericPoolInput
from infrahub.graphql.types.ownership import OWNERS_INPUT_DESCRIPTION, SOURCES_INPUT_DESCRIPTION, MetadataNodeInput


class BaseAttributeCreate(InputObjectType):
    is_protected = Boolean(required=False, deprecation_reason=IS_PROTECTED_INPUT_DEPRECATION_REASON)
    source = String(required=False, deprecation_reason=SOURCE_DEPRECATION_REASON)
    sources = List(NonNull(MetadataNodeInput), required=False, description=SOURCES_INPUT_DESCRIPTION)
    owner = String(required=False, deprecation_reason=OWNER_DEPRECATION_REASON)
    owners = List(NonNull(MetadataNodeInput), required=False, description=OWNERS_INPUT_DESCRIPTION)

    @classmethod
    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        registry.input_type[cls.__name__] = cls


class BaseAttributeUpdate(InputObjectType):
    is_default = Boolean(required=False)
    is_protected = Boolean(required=False, deprecation_reason=IS_PROTECTED_INPUT_DEPRECATION_REASON)
    source = String(required=False, deprecation_reason=SOURCE_DEPRECATION_REASON)
    sources = List(NonNull(MetadataNodeInput), required=False, description=SOURCES_INPUT_DESCRIPTION)
    owner = String(required=False, deprecation_reason=OWNER_DEPRECATION_REASON)
    owners = List(NonNull(MetadataNodeInput), required=False, description=OWNERS_INPUT_DESCRIPTION)

    @classmethod
    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        registry.input_type[cls.__name__] = cls


class TextAttributeCreate(BaseAttributeCreate):
    value = String(required=False)


class TextAttributeUpdate(BaseAttributeUpdate):
    value = String(required=False)


class StringAttributeCreate(BaseAttributeCreate):
    value = String(required=False)


class StringAttributeUpdate(BaseAttributeUpdate):
    value = String(required=False)


class NumberAttributeCreate(BaseAttributeCreate):
    value = BigInt(required=False)
    from_pool = GenericPoolInput(required=False)


class NumberAttributeUpdate(BaseAttributeUpdate):
    value = BigInt(required=False)
    from_pool = GenericPoolInput(required=False)


class IntAttributeCreate(BaseAttributeCreate):
    value = Int(required=False)


class IntAttributeUpdate(BaseAttributeUpdate):
    value = Int(required=False)


class CheckboxAttributeCreate(BaseAttributeCreate):
    value = Boolean(required=False)


class CheckboxAttributeUpdate(BaseAttributeUpdate):
    value = Boolean(required=False)


class BoolAttributeCreate(BaseAttributeCreate):
    value = Boolean(required=False)


class BoolAttributeUpdate(BaseAttributeUpdate):
    value = Boolean(required=False)


class ListAttributeCreate(BaseAttributeCreate):
    value = GenericScalar(required=False)


class ListAttributeUpdate(BaseAttributeUpdate):
    value = GenericScalar(required=False)


class JSONAttributeCreate(BaseAttributeCreate):
    value = GenericScalar(required=False)


class JSONAttributeUpdate(BaseAttributeUpdate):
    value = GenericScalar(required=False)


class AnyAttributeCreate(BaseAttributeCreate):
    value = GenericScalar(required=False)


class AnyAttributeUpdate(BaseAttributeUpdate):
    value = GenericScalar(required=False)
