from __future__ import annotations

from tests.unit.core.schema.processed_schema_fixture import (
    PROCESSED_SCHEMA_FIXTURE,
    REGENERATE_COMMAND,
    read_processed_schema_fixture,
    schema_from_stored,
    stored_schema,
)


def test_processing_a_stored_schema_again_gives_the_schema_that_was_stored() -> None:
    """A load on a branch saves what processing changes in its stored schema with no operation, which no merge applies."""
    stored = read_processed_schema_fixture()
    schema = schema_from_stored(stored)

    schema.process()

    assert stored_schema(schema) == stored, (
        "Processing now changes a schema that a branch already stored. Add a graph migration that processes and saves "
        f"the schema again on every branch, then write {PROCESSED_SCHEMA_FIXTURE.name} again with `{REGENERATE_COMMAND}`."
    )
