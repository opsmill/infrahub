from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from typing import TYPE_CHECKING

from infrahub.core.schema.renames.file_checker import SchemaRenameFileChecker
from infrahub.core.schema.renames.resolver import SchemaRenameResolver
from infrahub.core.schema.submitted_ids.repository import SchemaElementRepository
from infrahub.core.schema.submitted_ids.resolver import SubmittedSchemaIdResolver
from infrahub.exceptions import SchemaNotValidError

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.schema import SchemaRoot, SchemaWarning
    from infrahub.core.schema.cleared_fields import SchemaFieldClears
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.candidate import SchemaCandidate, SchemaCandidateBuilder
    from infrahub.database import InfrahubDatabase


def _merge_candidate_schemas(schemas: Sequence[SchemaRoot]) -> SchemaRoot:
    """Merge multiple schemas into one suitable to be loaded.

    Raises:
        ValueError: When the provided sequence of schemas is empty.

    """
    if not schemas:
        raise ValueError("Cannot merge an empty list of schemas")

    merged = schemas[0]
    for schema in schemas[1:]:
        merged = merged.merge(schema=schema)

    return merged


def build_candidate_from_schemas(
    *,
    candidate_builder: SchemaCandidateBuilder,
    branch_schema: SchemaBranch,
    default_branch_schema: SchemaBranch,
    schemas: Sequence[SchemaRoot],
    clears: SchemaFieldClears,
) -> SchemaCandidate:
    """Merge the schema files of a request and build their candidate schema over the branch schema.

    Raises:
        SchemaNotValidError: When the files cannot be merged or laid over the branch schema, or when the candidate
            is not a valid update of the branch schema.
        SchemaNotFoundError: When a file gives a kind of the branch schema an ID that the branch schema does not hold.
        SchemaOperationsRebuildError: When the operations built from the files cannot be applied, or when the schema
            they build differs from the files laid over the branch schema.

    """
    try:
        candidate = candidate_builder.from_schema_root(
            branch_schema=branch_schema,
            schema_root=_merge_candidate_schemas(schemas=schemas),
            default_branch_schema=default_branch_schema,
            clears=clears,
        )
    except ValueError as exc:
        raise SchemaNotValidError(message=str(exc)) from exc

    if candidate.validation.errors:
        raise SchemaNotValidError(message=", ".join([error.to_string() for error in candidate.validation.errors]))

    return candidate


@dataclass(frozen=True)
class SubmittedSchemaCandidate:
    candidate: SchemaCandidate
    id_warnings: list[SchemaWarning]
    rename_warnings: list[SchemaWarning]


async def build_candidate_from_submitted_schemas(
    *,
    db: InfrahubDatabase,
    candidate_builder: SchemaCandidateBuilder,
    branch_schema: SchemaBranch,
    default_branch_schema: SchemaBranch,
    schemas: Sequence[SchemaRoot],
    clears: SchemaFieldClears,
    file_clears: Sequence[SchemaFieldClears],
) -> SubmittedSchemaCandidate:
    """Resolve the renames and IDs of the submitted schema files, then build their candidate schema over the branch schema.

    `clears` is what the files state together and `file_clears` what each file states, in the order of `schemas`.

    Raises:
        SchemaNotValidError: When a `migrate` block or a submitted ID refuses the load, or the candidate is not a
            valid update of the branch schema.
        SchemaNotFoundError: When a file gives a kind of the branch schema an ID that the branch schema does not hold.
        SchemaOperationsRebuildError: When the operations built from the files cannot be applied, or when the schema
            they build differs from the files laid over the branch schema.

    """
    # The file check runs first, because the ID resolution removes an `id` that no schema vertex holds.
    file_errors = SchemaRenameFileChecker().check(branch_schema=branch_schema, schemas=schemas, file_clears=file_clears)
    if file_errors:
        raise SchemaNotValidError(message=", ".join(file_errors))

    renames = SchemaRenameResolver().resolve(branch_schema=branch_schema, schemas=list(schemas))
    if renames.errors:
        raise SchemaNotValidError(message=", ".join(renames.errors))

    resolution = await SubmittedSchemaIdResolver(lookup=SchemaElementRepository(db=db)).resolve(
        branch_schema=branch_schema, schemas=renames.schemas
    )
    if resolution.errors:
        raise SchemaNotValidError(message=", ".join(resolution.errors))

    candidate = build_candidate_from_schemas(
        candidate_builder=candidate_builder,
        branch_schema=branch_schema,
        default_branch_schema=default_branch_schema,
        schemas=resolution.schemas,
        clears=dataclasses.replace(clears, stored_ids=(*clears.stored_ids, *renames.resolved_ids.items())),
    )
    return SubmittedSchemaCandidate(
        candidate=candidate, id_warnings=resolution.warnings, rename_warnings=renames.warnings
    )
