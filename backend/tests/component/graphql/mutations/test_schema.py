from collections.abc import Callable
from typing import Any, Generator

import pytest
from graphql import GraphQLError

from infrahub import lock
from infrahub.auth.session import AccountSession
from infrahub.components import ComponentType
from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.initialization import create_branch
from infrahub.core.merge.write_blocker import MergeProtectionState, MergeWriteBlocker
from infrahub.core.node import Node
from infrahub.core.schema import SchemaRoot
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.database import InfrahubDatabase
from infrahub.exceptions import ValidationError
from infrahub.graphql.initialization import prepare_graphql_params
from infrahub.graphql.mutations.schema import validate_kind, validate_kind_dropdown, validate_kind_enum
from infrahub.services import InfrahubServices
from infrahub.services.component import InfrahubComponent
from tests.adapters.cache import MemoryCache
from tests.adapters.message_bus import BusRecorder
from tests.helpers.graphql import graphql
from tests.helpers.schema.choices import do_choices_schema
from tests.helpers.schema_load import lab_node_names, lab_node_schema, load_schema_on_branch, store_the_registry_schema
from tests.helpers.schema_lock import ActingLockRegistry, SchemaLockAction


async def test_delete_last_dropdown_option(
    db: InfrahubDatabase,
    default_permission_backend: Generator[None, Any, Any],
    default_branch: Branch,
    choices_schema: None,
    session_admin: AccountSession,
) -> None:
    query = """
    mutation {
        SchemaDropdownRemove(data: {kind: "TestChoice", attribute: "temperature_scale", dropdown: "celsius"}) {
            ok
        }
    }
    """
    default_branch.update_schema_hash()
    service = await _new_api_server_service(db=db)
    gql_params = await prepare_graphql_params(
        db=db, branch=default_branch, account_session=session_admin, service=service
    )
    result = await graphql(
        schema=gql_params.schema,
        source=query,
        context_value=gql_params.context,
        root_value=None,
        variable_values={},
    )
    assert result.errors
    assert len(result.errors) == 1
    assert "Unable to remove the last dropdown on TestChoice in attribute temperature_scale" in str(result.errors[0])


async def test_delete_last_enum_option(
    db: InfrahubDatabase,
    default_permission_backend: Generator[None, Any, Any],
    default_branch: Branch,
    choices_schema: None,
    session_admin: AccountSession,
) -> None:
    query = """
    mutation {
        SchemaEnumRemove(data: {kind: "BaseChoice", attribute: "measuring_system", enum: "metric"}) {
            ok
        }
    }
    """
    default_branch.update_schema_hash()
    service = await _new_api_server_service(db=db)
    gql_params = await prepare_graphql_params(
        db=db, branch=default_branch, account_session=session_admin, service=service
    )
    result = await graphql(
        schema=gql_params.schema,
        source=query,
        context_value=gql_params.context,
        root_value=None,
        variable_values={},
    )
    assert result.errors
    assert len(result.errors) == 1
    assert "Unable to remove the last enum on BaseChoice in attribute measuring_system" in str(result.errors[0])


async def test_delete_enum_option_that_does_not_exist(
    db: InfrahubDatabase,
    default_permission_backend: Generator[None, Any, Any],
    default_branch: Branch,
    choices_schema: None,
    session_admin: AccountSession,
) -> None:
    query = """
    mutation {
        SchemaEnumRemove(data: {kind: "BaseChoice", attribute: "color", enum: "yellow"}) {
            ok
        }
    }
    """
    default_branch.update_schema_hash()
    service = await _new_api_server_service(db=db)
    gql_params = await prepare_graphql_params(
        db=db, branch=default_branch, account_session=session_admin, service=service
    )
    result = await graphql(
        schema=gql_params.schema,
        source=query,
        context_value=gql_params.context,
        root_value=None,
        variable_values={},
    )
    assert result.errors
    assert len(result.errors) == 1
    assert "The enum value yellow does not exists on BaseChoice in attribute color" in str(result.errors[0])


async def test_delete_drop_option_that_does_not_exist(
    db: InfrahubDatabase,
    default_permission_backend: Generator[None, Any, Any],
    default_branch: Branch,
    choices_schema: None,
    session_admin: AccountSession,
) -> None:
    query = """
    mutation {
        SchemaDropdownRemove(data: {kind: "BaseChoice", attribute: "section", dropdown: "ci"}) {
            ok
        }
    }
    """
    default_branch.update_schema_hash()
    service = await _new_api_server_service(db=db)
    gql_params = await prepare_graphql_params(
        db=db, branch=default_branch, account_session=session_admin, service=service
    )
    result = await graphql(
        schema=gql_params.schema,
        source=query,
        context_value=gql_params.context,
        root_value=None,
        variable_values={},
    )
    assert result.errors
    assert len(result.errors) == 1
    assert "The dropdown value ci does not exists on BaseChoice in attribute section" in str(result.errors[0])


async def test_add_enum_option_that_exist(
    db: InfrahubDatabase,
    default_permission_backend: Generator[None, Any, Any],
    default_branch: Branch,
    choices_schema: None,
    session_admin: AccountSession,
) -> None:
    query = """
    mutation {
        SchemaEnumAdd(data: {kind: "BaseChoice", attribute: "color", enum: "red"}) {
            ok
        }
    }
    """
    default_branch.update_schema_hash()
    service = await _new_api_server_service(db=db)
    gql_params = await prepare_graphql_params(
        db=db, branch=default_branch, account_session=session_admin, service=service
    )
    result = await graphql(
        schema=gql_params.schema,
        source=query,
        context_value=gql_params.context,
        root_value=None,
        variable_values={},
    )
    assert result.errors
    assert len(result.errors) == 1
    assert "The enum value red already exists on BaseChoice in attribute color" in str(result.errors[0])


async def test_delete_dropdown_option_in_use(
    db: InfrahubDatabase,
    default_permission_backend: Generator[None, Any, Any],
    default_branch: Branch,
    choices_schema: None,
    session_admin: AccountSession,
) -> None:
    obj1 = await Node.init(db=db, schema="TestChoice")
    await obj1.new(db=db, name="test-passive-01", status="passive", temperature_scale="celsius")
    await obj1.save(db=db)

    query = """
    mutation {
        SchemaDropdownRemove(data: {kind: "TestChoice", attribute: "temperature_scale", dropdown: "celsius"}) {
            ok
        }
    }
    """
    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=default_branch, account_session=session_admin)
    result = await graphql(
        schema=gql_params.schema,
        source=query,
        context_value=gql_params.context,
        root_value=None,
        variable_values={},
    )
    assert result.errors
    assert len(result.errors) == 1
    assert "There are still TestChoice objects using this dropdown" in str(result.errors[0])


async def test_add_enum_option_success(
    db: InfrahubDatabase,
    default_permission_backend: Generator[None, Any, Any],
    default_branch: Branch,
    choices_schema: None,
    session_admin: AccountSession,
) -> None:
    cache = MemoryCache()
    bus = BusRecorder()
    service = await InfrahubServices.new(
        database=db,
        message_bus=bus,
        cache=cache,
        component_type=ComponentType.API_SERVER,
        component=InfrahubComponent(cache=cache, db=db, message_bus=bus, component_type=ComponentType.API_SERVER),
    )

    query = """
    mutation {
        SchemaEnumAdd(data: {kind: "BaseChoice", attribute: "color", enum: "yellow"}) {
            ok
        }
    }
    """
    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(
        db=db, branch=default_branch, account_session=session_admin, service=service
    )
    result = await graphql(
        schema=gql_params.schema,
        source=query,
        context_value=gql_params.context,
        root_value=None,
        variable_values={},
    )
    assert result.errors is None
    assert result.data
    assert result.data["SchemaEnumAdd"]["ok"] is True

    schema_after = registry.schema.get_schema_branch(name=default_branch.name)
    base_choice = schema_after.get(name="BaseChoice", duplicate=False)
    color_attr = base_choice.get_attribute("color")
    assert color_attr.enum
    assert "yellow" in color_attr.enum
    assert color_attr.enum == ["red", "green", "blue", "yellow"]


async def test_remove_enum_option_success(
    db: InfrahubDatabase,
    default_permission_backend: Generator[None, Any, Any],
    default_branch: Branch,
    choices_schema: None,
    session_admin: AccountSession,
) -> None:
    cache = MemoryCache()
    bus = BusRecorder()
    service = await InfrahubServices.new(
        database=db,
        message_bus=bus,
        cache=cache,
        component_type=ComponentType.API_SERVER,
        component=InfrahubComponent(cache=cache, db=db, message_bus=bus, component_type=ComponentType.API_SERVER),
    )

    query = """
    mutation {
        SchemaEnumRemove(data: {kind: "BaseChoice", attribute: "color", enum: "green"}) {
            ok
        }
    }
    """
    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(
        db=db, branch=default_branch, account_session=session_admin, service=service
    )
    result = await graphql(
        schema=gql_params.schema,
        source=query,
        context_value=gql_params.context,
        root_value=None,
        variable_values={},
    )
    assert result.errors is None
    assert result.data
    assert result.data["SchemaEnumRemove"]["ok"] is True

    schema_after = registry.schema.get_schema_branch(name=default_branch.name)
    base_choice = schema_after.get(name="BaseChoice", duplicate=False)
    color_attr = base_choice.get_attribute("color")
    assert color_attr.enum
    assert "green" not in color_attr.enum
    assert color_attr.enum == ["red", "blue"]


async def test_add_enum_option_does_not_corrupt_schema_cache(
    db: InfrahubDatabase,
    default_permission_backend: Generator[None, Any, Any],
    default_branch: Branch,
    choices_schema: None,
    session_admin: AccountSession,
) -> None:
    cache = MemoryCache()
    bus = BusRecorder()
    service = await InfrahubServices.new(
        database=db,
        message_bus=bus,
        cache=cache,
        component_type=ComponentType.API_SERVER,
        component=InfrahubComponent(cache=cache, db=db, message_bus=bus, component_type=ComponentType.API_SERVER),
    )

    schema_before = registry.schema.get_schema_branch(name=default_branch.name).duplicate()
    test_choice_schema = schema_before.get(name="TestChoice", duplicate=False)
    assert test_choice_schema is not None

    original_status_attr = test_choice_schema.get_attribute("status")
    assert original_status_attr.enum
    original_enums = list(original_status_attr.enum)
    assert original_enums == ["active", "passive"]

    query = """
    mutation {
        SchemaEnumAdd(data: {kind: "TestChoice", attribute: "status", enum: "inactive"}) {
            ok
        }
    }
    """
    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(
        db=db, branch=default_branch, account_session=session_admin, service=service
    )
    result = await graphql(
        schema=gql_params.schema,
        source=query,
        context_value=gql_params.context,
        root_value=None,
        variable_values={},
    )
    assert result.errors is None
    assert result.data
    assert result.data["SchemaEnumAdd"]["ok"] is True

    schema_after = registry.schema.get_schema_branch(name=default_branch.name)
    test_choice_after = schema_after.get(name="TestChoice", duplicate=False)
    status_attr_after = test_choice_after.get_attribute("status")
    assert status_attr_after.enum
    enums_after = list(status_attr_after.enum)
    assert "inactive" in enums_after, f"Enum 'inactive' not found in choices: {enums_after}"
    assert "active" in enums_after

    mutated_status_attr = test_choice_schema.get_attribute("status")
    assert mutated_status_attr.enum
    mutated_enums = list(mutated_status_attr.enum)
    assert "inactive" not in mutated_enums, (
        f"Cached schema object was mutated in-place: {mutated_enums!r} instead of {original_enums!r}"
    )


async def test_delete_enum_option_in_use(
    db: InfrahubDatabase,
    default_permission_backend: Generator[None, Any, Any],
    default_branch: Branch,
    choices_schema: None,
    session_admin: AccountSession,
) -> None:
    obj1 = await Node.init(db=db, schema="TestChoice")
    await obj1.new(db=db, name="test-passive-01", status="passive")
    await obj1.save(db=db)

    query = """
    mutation {
        SchemaEnumRemove(data: {kind: "TestChoice", attribute: "status", enum: "passive"}) {
            ok
        }
    }
    """
    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=default_branch, account_session=session_admin)
    result = await graphql(
        schema=gql_params.schema,
        source=query,
        context_value=gql_params.context,
        root_value=None,
        variable_values={},
    )
    assert result.errors
    assert len(result.errors) == 1
    assert "There are still TestChoice objects using this enum" in str(result.errors[0])


async def test_validate_kind_exceptions(db: InfrahubDatabase, choices_schema: None) -> None:
    node = await Node.init(db=db, schema="TestChoice")
    restricted_node = await Node.init(db=db, schema="LineageOwner")

    with pytest.raises(ValidationError) as exc:
        validate_kind(kind=restricted_node._schema, attribute="status")

    assert "Operation not allowed for LineageOwner in restricted namespace Lineage" in str(exc.value)

    with pytest.raises(ValidationError) as exc:
        validate_kind(kind=node._schema, attribute="no_attribute")

    assert "Attribute no_attribute does not exist on TestChoice" in str(exc.value)

    with pytest.raises(ValidationError) as exc:
        validate_kind(kind=node._schema, attribute="color")

    assert "Attribute color on TestChoice is inherited and must be changed on the generic" in str(exc.value)


async def test_validate_kind_dropdown_exceptions(db: InfrahubDatabase, choices_schema: None) -> None:
    node = await Node.init(db=db, schema="TestChoice")

    with pytest.raises(ValidationError) as exc:
        validate_kind_dropdown(kind=node._schema, attribute="comment")

    assert "Attribute comment on TestChoice is not a Dropdown" in str(exc.value)


async def test_validate_kind_enum_exceptions(db: InfrahubDatabase, choices_schema: None) -> None:
    node = await Node.init(db=db, schema="TestChoice")

    with pytest.raises(ValidationError) as exc:
        validate_kind_enum(kind=node._schema, attribute="comment")

    assert "Attribute comment on TestChoice is not an enum" in str(exc.value)


async def test_add_dropdown_option_does_not_corrupt_schema_cache(
    db: InfrahubDatabase,
    default_permission_backend: None,
    default_branch: Branch,
    choices_schema: None,
    session_admin: AccountSession,
) -> None:
    """Test that adding a dropdown option does not corrupt the schema cache.

    This test reproduces issue #7780 where adding a dropdown option via the UI
    would modify the cached schema object directly, causing hash mismatches when
    other code paths tried to retrieve the schema.

    The bug occurs when:
    1. Schema is fetched with duplicate=False (returns cached object)
    2. The cached object is mutated (e.g., adding a dropdown option)
    3. The mutated object's hash changes, but old hash key remains in cache (stale)
    4. When purge_inactive_branches runs, it computes hashes to keep using get_hash()
       which returns the NEW hash, so the OLD hash entry gets deleted
    5. Any code with a reference to a SchemaBranch using the old hash fails
    """
    cache = MemoryCache()
    bus = BusRecorder()
    service = await InfrahubServices.new(
        database=db,
        message_bus=bus,
        cache=cache,
        component_type=ComponentType.API_SERVER,
        component=InfrahubComponent(cache=cache, db=db, message_bus=bus, component_type=ComponentType.API_SERVER),
    )

    # Get the schema branch BEFORE the mutation - this simulates another process
    # that cached the schema branch (e.g., another API request in flight).
    # We use duplicate() to get a separate SchemaBranch instance that shares the cache.
    schema_before = registry.schema.get_schema_branch(name=default_branch.name).duplicate()

    # Verify the schema is retrievable with the original hash
    test_choice_schema = schema_before.get(name="TestChoice", duplicate=False)
    assert test_choice_schema is not None

    # Get the original choices BEFORE mutation
    original_temp_attr = test_choice_schema.get_attribute("temperature_scale")
    assert original_temp_attr.choices
    original_choices = [c.name for c in original_temp_attr.choices]
    assert original_choices == ["celsius"]

    query = """
    mutation {
        SchemaDropdownAdd(data: {kind: "TestChoice", attribute: "temperature_scale", dropdown: "fahrenheit"}) {
            ok
            object {
                value
            }
        }
    }
    """
    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(
        db=db, branch=default_branch, account_session=session_admin, service=service
    )
    result = await graphql(
        schema=gql_params.schema,
        source=query,
        context_value=gql_params.context,
        root_value=None,
        variable_values={},
    )
    assert result.errors is None
    assert result.data
    assert result.data["SchemaDropdownAdd"]["ok"] is True
    assert result.data["SchemaDropdownAdd"]["object"]["value"] == "fahrenheit"

    # Verify that the new dropdown was actually saved by checking the registry
    schema_after = registry.schema.get_schema_branch(name=default_branch.name)
    test_choice_after = schema_after.get(name="TestChoice", duplicate=False)
    temp_attr_after = test_choice_after.get_attribute("temperature_scale")
    assert temp_attr_after.choices
    choices_after = [c.name for c in temp_attr_after.choices]
    assert "fahrenheit" in choices_after, f"Dropdown 'fahrenheit' not found in choices: {choices_after}"
    assert "celsius" in choices_after

    # The bug: The mutation modified the cached schema object in-place (with duplicate=False),
    # so test_choice_schema (which we got before the mutation) now has the new dropdown too.
    # This proves the cached object was mutated rather than a copy being modified.
    mutated_temp_attr = test_choice_schema.get_attribute("temperature_scale")
    assert mutated_temp_attr.choices
    mutated_choices = [c.name for c in mutated_temp_attr.choices]

    # If the fix is NOT in place, the original object was mutated:
    # mutated_choices will contain "fahrenheit" even though we got it before the mutation
    if "fahrenheit" in mutated_choices:
        pytest.fail(
            f"Bug #7780: Cached schema object was mutated in-place. "
            f"Original object now has choices {mutated_choices} instead of ['celsius']"
        )


@pytest.fixture
def acting_on_the_schema_lock(monkeypatch: pytest.MonkeyPatch) -> Callable[[InfrahubServices, SchemaLockAction], None]:
    """Return a function that makes the global schema lock run an action when it is requested."""
    local_only = lock.registry.connection is None

    def install(service: InfrahubServices, action: SchemaLockAction) -> None:
        monkeypatch.setattr(lock, "registry", ActingLockRegistry(service=service, local_only=local_only, action=action))

    return install


async def _start_a_merge(service: InfrahubServices) -> None:
    await MergeWriteBlocker(cache=service.cache).set(branch="feature", state=MergeProtectionState.MERGING)


async def _complete_the_merge_of_feature(service: InfrahubServices) -> None:
    async with service.database.start_session() as db:
        feature = await Branch.get_by_name(db=db, name="feature")
        feature.status = BranchStatus.MERGED
        await feature.save(db=db)


async def _describe_feature_while_waiting(service: InfrahubServices) -> None:
    async with service.database.start_session() as db:
        feature = await Branch.get_by_name(db=db, name="feature")
        feature.description = "changed while the mutation waited"
        await feature.save(db=db)


async def _new_api_server_service(db: InfrahubDatabase) -> InfrahubServices:
    cache = MemoryCache()
    bus = BusRecorder()
    return await InfrahubServices.new(
        database=db,
        message_bus=bus,
        cache=cache,
        component_type=ComponentType.API_SERVER,
        component=InfrahubComponent(cache=cache, db=db, message_bus=bus, component_type=ComponentType.API_SERVER),
    )


_ADD_YELLOW_TO_COLOR = """
mutation {
    SchemaEnumAdd(data: {kind: "BaseChoice", attribute: "color", enum: "yellow"}) {
        ok
    }
}
"""


_ADD_CI_TO_SECTION = """
mutation {
    SchemaDropdownAdd(data: {kind: "BaseChoice", attribute: "section", dropdown: "ci"}) {
        ok
    }
}
"""


_REMOVE_CI_FROM_SECTION = """
mutation {
    SchemaDropdownRemove(data: {kind: "BaseChoice", attribute: "section", dropdown: "ci"}) {
        ok
    }
}
"""


_ADD_IMPERIAL_TO_MEASURING_SYSTEM = """
mutation {
    SchemaEnumAdd(data: {kind: "BaseChoice", attribute: "measuring_system", enum: "imperial"}) {
        ok
    }
}
"""


_ADD_PURPLE_TO_COLOR = """
mutation {
    SchemaEnumAdd(data: {kind: "BaseChoice", attribute: "color", enum: "purple"}) {
        ok
    }
}
"""


async def test_add_enum_option_refused_when_a_merge_starts_while_it_waits_for_the_schema_lock(
    db: InfrahubDatabase,
    default_permission_backend: Generator[None, Any, Any],
    default_branch: Branch,
    choices_schema: None,
    session_admin: AccountSession,
    acting_on_the_schema_lock: Callable[[InfrahubServices, SchemaLockAction], None],
) -> None:
    """A mutation that passed the write gate before a merge started refuses to write once it holds the schema lock."""
    service = await _new_api_server_service(db=db)
    acting_on_the_schema_lock(service, _start_a_merge)
    default_branch.update_schema_hash()
    stored_hash_before = (await Branch.get_by_name(db=db, name=default_branch.name)).schema_hash
    gql_params = await prepare_graphql_params(
        db=db, branch=default_branch, account_session=session_admin, service=service
    )

    result = await graphql(
        schema=gql_params.schema,
        source=_ADD_YELLOW_TO_COLOR,
        context_value=gql_params.context,
        root_value=None,
        variable_values={},
    )

    assert result.errors is not None
    assert [error.message for error in result.errors] == [
        "A merge is currently in progress; writes are temporarily blocked. Please retry shortly."
    ]
    color_attr = (
        registry.schema.get_schema_branch(name=default_branch.name).get(name="BaseChoice").get_attribute("color")
    )
    assert color_attr.enum == ["red", "green", "blue"]
    stored_hash_after = (await Branch.get_by_name(db=db, name=default_branch.name)).schema_hash
    assert stored_hash_after == stored_hash_before


async def test_add_enum_option_refused_when_its_branch_is_merged_while_it_waits_for_the_schema_lock(
    db: InfrahubDatabase,
    default_permission_backend: Generator[None, Any, Any],
    default_branch: Branch,
    choices_schema: None,
    session_admin: AccountSession,
    acting_on_the_schema_lock: Callable[[InfrahubServices, SchemaLockAction], None],
) -> None:
    """A mutation on a branch whose merge completed while it waited for the schema lock refuses to write to it."""
    feature = await create_branch(branch_name="feature", db=db)
    registry.branch[feature.name] = feature
    feature.update_schema_hash()
    stored_hash_before = (await Branch.get_by_name(db=db, name=feature.name)).schema_hash
    service = await _new_api_server_service(db=db)
    acting_on_the_schema_lock(service, _complete_the_merge_of_feature)
    gql_params = await prepare_graphql_params(db=db, branch=feature, account_session=session_admin, service=service)

    result = await graphql(
        schema=gql_params.schema,
        source=_ADD_YELLOW_TO_COLOR,
        context_value=gql_params.context,
        root_value=None,
        variable_values={},
    )

    assert result.errors is not None
    assert [error.message for error in result.errors] == [
        "Branch 'feature' has been merged and is read-only. No modifications are allowed."
    ]
    color_attr = registry.schema.get_schema_branch(name=feature.name).get(name="BaseChoice").get_attribute("color")
    assert color_attr.enum == ["red", "green", "blue"]
    stored_hash_after = (await Branch.get_by_name(db=db, name=feature.name)).schema_hash
    assert stored_hash_after == stored_hash_before


async def test_add_enum_option_keeps_a_branch_change_made_while_it_waits_for_the_schema_lock(
    db: InfrahubDatabase,
    default_permission_backend: Generator[None, Any, Any],
    default_branch: Branch,
    choices_schema: None,
    session_admin: AccountSession,
    acting_on_the_schema_lock: Callable[[InfrahubServices, SchemaLockAction], None],
) -> None:
    """A mutation saves the branch as the database holds it once it has the schema lock, not as the request read it."""
    feature = await create_branch(branch_name="feature", db=db)
    registry.branch[feature.name] = feature
    service = await _new_api_server_service(db=db)
    acting_on_the_schema_lock(service, _describe_feature_while_waiting)
    gql_params = await prepare_graphql_params(db=db, branch=feature, account_session=session_admin, service=service)

    result = await graphql(
        schema=gql_params.schema,
        source=_ADD_YELLOW_TO_COLOR,
        context_value=gql_params.context,
        root_value=None,
        variable_values={},
    )

    assert result.errors is None
    assert result.data == {"SchemaEnumAdd": {"ok": True}}
    stored_feature = await Branch.get_by_name(db=db, name="feature")
    assert stored_feature.description == "changed while the mutation waited"
    color_attr = registry.schema.get_schema_branch(name=feature.name).get(name="BaseChoice").get_attribute("color")
    assert color_attr.enum == ["red", "green", "blue", "yellow"]
    assert registry.branch[feature.name].active_schema_hash.main == stored_feature.active_schema_hash.main


@pytest.fixture(scope="class")
async def main_with_stored_schema(
    db: InfrahubDatabase,
    default_permission_backend_scope_class: None,
    default_branch_scope_class: Branch,
    node_group_schema_scope_class: None,
    session_admin_scope_class: AccountSession,
) -> Branch:
    """The default branch with its whole registry schema stored in the database, as a deployed database holds it."""
    do_choices_schema(branch=default_branch_scope_class)
    main = registry.get_branch_from_registry(branch=default_branch_scope_class.name)
    await store_the_registry_schema(db=db, branch=main)
    return main


async def _run_mutation(
    db: InfrahubDatabase, branch: Branch, session: AccountSession, service: InfrahubServices, source: str
) -> list[GraphQLError] | None:
    params = await prepare_graphql_params(db=db, branch=branch, account_session=session, service=service)
    result = await graphql(
        schema=params.schema, source=source, context_value=params.context, root_value=None, variable_values={}
    )
    return result.errors


class TestSchemaMutationOnAProcessWithALaggingRegistry:
    """Each test changes its own attribute, so the tests share one stored schema without depending on each other."""

    @staticmethod
    async def _lag_behind_the_next_stored_change(db: InfrahubDatabase, branch_name: str) -> tuple[Branch, SchemaBranch]:
        return await Branch.get_by_name(db=db, name=branch_name), registry.schema.get_schema_branch(
            name=branch_name
        ).duplicate()

    @staticmethod
    def _serve(branch: Branch, schema: SchemaBranch) -> None:
        # The process handling the mutation has not refreshed since the other process stored its change.
        registry.schema.set_schema_branch(name=branch.name, schema=schema)
        registry.branch[branch.name] = branch

    async def test_add_enum_option_keeps_a_schema_another_process_stored(
        self, db: InfrahubDatabase, main_with_stored_schema: Branch, session_admin_scope_class: AccountSession
    ) -> None:
        """A mutation handled by a process whose registry has not seen a stored schema change keeps that change."""
        service = await _new_api_server_service(db=db)
        main = main_with_stored_schema
        cached_main, cached_schema = await self._lag_behind_the_next_stored_change(db=db, branch_name=main.name)
        await load_schema_on_branch(
            db=db,
            branch=registry.get_branch_from_registry(branch=main.name),
            schema=SchemaRoot(**lab_node_schema(name="Xnet")),
        )
        assert lab_node_names(await registry.schema.load_schema_from_db(db=db, branch=main.name)) == {"LabXnet"}
        self._serve(branch=cached_main, schema=cached_schema)

        errors = await _run_mutation(
            db=db,
            branch=cached_main,
            session=session_admin_scope_class,
            service=service,
            source=_ADD_IMPERIAL_TO_MEASURING_SYSTEM,
        )

        assert errors is None
        stored_main = await Branch.get_by_name(db=db, name=main.name)
        stored_schema = await registry.schema.load_schema_from_db(db=db, branch=stored_main)
        assert lab_node_names(stored_schema) == {"LabXnet"}
        stored_values = stored_schema.get(name="BaseChoice").get_attribute("measuring_system").enum
        assert stored_values == ["metric", "imperial"]
        assert stored_main.active_schema_hash.main == stored_schema.get_hash()
        registry_schema = registry.schema.get_schema_branch(name=main.name)
        assert lab_node_names(registry_schema) == {"LabXnet"}
        assert registry_schema.get(name="BaseChoice").get_attribute("measuring_system").enum == ["metric", "imperial"]
        assert registry_schema.get_hash() == stored_schema.get_hash()
        assert registry.get_branch_from_registry(branch=main.name).active_schema_hash.main == stored_schema.get_hash()

    async def test_add_enum_option_keeps_an_option_another_process_stored_on_the_same_attribute(
        self, db: InfrahubDatabase, main_with_stored_schema: Branch, session_admin_scope_class: AccountSession
    ) -> None:
        """A mutation handled by a process whose registry lags a stored change to the same attribute keeps that change."""
        service = await _new_api_server_service(db=db)
        main = main_with_stored_schema
        cached_main, cached_schema = await self._lag_behind_the_next_stored_change(db=db, branch_name=main.name)
        other_process_errors = await _run_mutation(
            db=db,
            branch=registry.get_branch_from_registry(branch=main.name),
            session=session_admin_scope_class,
            service=service,
            source=_ADD_PURPLE_TO_COLOR,
        )
        assert other_process_errors is None
        self._serve(branch=cached_main, schema=cached_schema)

        errors = await _run_mutation(
            db=db, branch=cached_main, session=session_admin_scope_class, service=service, source=_ADD_YELLOW_TO_COLOR
        )

        assert errors is None
        stored_main = await Branch.get_by_name(db=db, name=main.name)
        stored_schema = await registry.schema.load_schema_from_db(db=db, branch=stored_main)
        expected_colors = ["red", "green", "blue", "purple", "yellow"]
        assert stored_schema.get(name="BaseChoice").get_attribute("color").enum == expected_colors
        assert stored_main.active_schema_hash.main == stored_schema.get_hash()
        registry_schema = registry.schema.get_schema_branch(name=main.name)
        assert registry_schema.get(name="BaseChoice").get_attribute("color").enum == expected_colors
        assert registry_schema.get_hash() == stored_schema.get_hash()

    async def test_remove_dropdown_choice_another_process_stored(
        self, db: InfrahubDatabase, main_with_stored_schema: Branch, session_admin_scope_class: AccountSession
    ) -> None:
        """A process whose registry lags a stored choice can remove that choice."""
        service = await _new_api_server_service(db=db)
        main = main_with_stored_schema
        cached_main, cached_schema = await self._lag_behind_the_next_stored_change(db=db, branch_name=main.name)
        other_process_errors = await _run_mutation(
            db=db,
            branch=registry.get_branch_from_registry(branch=main.name),
            session=session_admin_scope_class,
            service=service,
            source=_ADD_CI_TO_SECTION,
        )
        assert other_process_errors is None
        self._serve(branch=cached_main, schema=cached_schema)

        errors = await _run_mutation(
            db=db,
            branch=cached_main,
            session=session_admin_scope_class,
            service=service,
            source=_REMOVE_CI_FROM_SECTION,
        )

        assert errors is None
        stored_main = await Branch.get_by_name(db=db, name=main.name)
        stored_schema = await registry.schema.load_schema_from_db(db=db, branch=stored_main)
        stored_choices = stored_schema.get(name="BaseChoice").get_attribute("section").choices or []
        assert [choice.name for choice in stored_choices] == ["frontend", "backend"]
        assert stored_main.active_schema_hash.main == stored_schema.get_hash()
        registry_schema = registry.schema.get_schema_branch(name=main.name)
        assert registry_schema.get_hash() == stored_schema.get_hash()
