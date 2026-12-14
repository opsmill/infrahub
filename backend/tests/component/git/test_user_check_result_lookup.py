from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.core.constants import InfrahubKind
from infrahub.core.node import Node
from infrahub.git.graphql_queries import StoredUserCheckQuery
from tests.helpers.graphql import graphql_query

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase


@dataclass(frozen=True)
class StoredCheck:
    node_id: str
    name: str
    check_instance_id: str | None


STORED_CHECKS = (
    StoredCheck(node_id="00000000-0000-4000-8000-000000000001", name="device-1", check_instance_id="instance-1"),
    StoredCheck(node_id="00000000-0000-4000-8000-000000000002", name="device-2", check_instance_id=None),
    StoredCheck(node_id="00000000-0000-4000-8000-000000000003", name="twin", check_instance_id="instance-twin-1"),
    StoredCheck(node_id="00000000-0000-4000-8000-000000000004", name="twin", check_instance_id="instance-twin-2"),
    StoredCheck(node_id="00000000-0000-4000-8000-000000000005", name="old-name", check_instance_id="instance-renamed"),
    StoredCheck(node_id="00000000-0000-4000-8000-000000000006", name="taken", check_instance_id="instance-other"),
)


@dataclass(frozen=True)
class LookupCase:
    name: str
    display_label: str
    check_instance_id: str | None
    expected: str | None


class TestUserCheckResultLookup:
    @pytest.fixture(scope="class")
    async def validator_id(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> str:
        proposed_change = await Node.init(db=db, schema=InfrahubKind.PROPOSEDCHANGE)
        await proposed_change.new(db=db, name="user-checks", source_branch="user-checks", destination_branch="main")
        await proposed_change.save(db=db)
        repository = await Node.init(db=db, schema=InfrahubKind.REPOSITORY)
        await repository.new(db=db, name="user-checks", location="https://github.com/test/checks.git")
        await repository.save(db=db)
        definition = await Node.init(db=db, schema=InfrahubKind.CHECKDEFINITION)
        await definition.new(
            db=db, name="device-check", file_path="checks/device.py", class_name="DeviceCheck", repository=repository
        )
        await definition.save(db=db)
        validator = await Node.init(db=db, schema=InfrahubKind.USERVALIDATOR)
        await validator.new(db=db, proposed_change=proposed_change, check_definition=definition, repository=repository)
        await validator.save(db=db)

        for stored in STORED_CHECKS:
            check = await Node.init(db=db, schema=InfrahubKind.STANDARDCHECK)
            await check.new(
                db=db,
                id=stored.node_id,
                name=stored.name,
                origin=repository.id,
                kind="CheckDefinition",
                conclusion="success",
                check_instance_id=stored.check_instance_id,
                validator=validator,
            )
            await check.save(db=db)

        return validator.id

    @pytest.mark.parametrize(
        "case",
        [
            LookupCase(
                name="by-check-instance",
                display_label="device-1",
                check_instance_id="instance-1",
                expected=STORED_CHECKS[0].node_id,
            ),
            LookupCase(
                name="by-name-among-checks-without-check-instance",
                display_label="device-2",
                check_instance_id="instance-2",
                expected=STORED_CHECKS[1].node_id,
            ),
            LookupCase(
                name="by-name-without-check-instance-to-look-for",
                display_label="device-2",
                check_instance_id=None,
                expected=STORED_CHECKS[1].node_id,
            ),
            LookupCase(
                name="name-of-a-check-of-another-check-instance-is-not-matched",
                display_label="taken",
                check_instance_id="instance-new",
                expected=None,
            ),
            LookupCase(
                name="same-name-first-member",
                display_label="twin",
                check_instance_id="instance-twin-1",
                expected=STORED_CHECKS[2].node_id,
            ),
            LookupCase(
                name="same-name-second-member",
                display_label="twin",
                check_instance_id="instance-twin-2",
                expected=STORED_CHECKS[3].node_id,
            ),
            LookupCase(
                name="renamed-member-keeps-its-check",
                display_label="new-name",
                check_instance_id="instance-renamed",
                expected=STORED_CHECKS[4].node_id,
            ),
            LookupCase(
                name="nothing-found", display_label="unknown", check_instance_id="instance-unknown", expected=None
            ),
        ],
        ids=lambda case: case.name,
    )
    async def test_lookup(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, validator_id: str, case: LookupCase
    ) -> None:
        lookup = StoredUserCheckQuery(
            validator_id=validator_id, name=case.display_label, check_instance_id=case.check_instance_id
        )

        result = await graphql_query(
            query=lookup.render_query(), db=db, branch=default_branch_scope_class, variables=lookup.variables()
        )

        assert result.errors is None
        assert result.data is not None
        assert lookup.parse_response(response=result.data) == case.expected
