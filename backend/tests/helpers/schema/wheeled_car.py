"""Small schemas loaded on a branch one after the other, to give the stored schema of a branch a known history."""

from infrahub.core.schema import AttributeSchema, GenericSchema, NodeSchema, SchemaRoot

CAR = NodeSchema(
    name="Car",
    namespace="Test",
    attributes=[AttributeSchema(name="name", kind="Text", unique=True)],
)

WHEELED = GenericSchema(
    name="Wheeled",
    namespace="Test",
    attributes=[AttributeSchema(name="wheel_count", kind="Number", optional=True)],
)

WHEELED_CAR = CAR.model_copy(deep=True)
WHEELED_CAR.inherit_from = ["TestWheeled"]

CAR_ONLY_SCHEMA = SchemaRoot(version="1.0", nodes=[CAR])
WHEELED_CAR_SCHEMA = SchemaRoot(version="1.0", generics=[WHEELED], nodes=[WHEELED_CAR])
