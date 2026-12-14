from uuid import uuid4

from fast_depends import Provider

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.context import InfrahubContext
from infrahub.core.branch import Branch
from infrahub.core.branch.tasks import delete_branch
from infrahub.core.initialization import create_branch
from infrahub.database import InfrahubDatabase
from infrahub.workers.dependencies import build_database
from tests.adapters.workflow import WorkflowRecorder
from tests.helpers.dependency_override import override_dependency
from tests.helpers.schema_change import staged_schemas_of_this_process

DELETED_BRANCH = "staged-then-deleted"
KEPT_BRANCH = "staged-and-kept"


async def test_deletion_of_a_branch_drops_its_staged_schema_from_the_cache_of_this_process(
    db: InfrahubDatabase,
    default_branch: Branch,
    dependency_provider: Provider,
    workflow_recorder: WorkflowRecorder,
) -> None:
    branch = await create_branch(db=db, branch_name=DELETED_BRANCH)
    context = InfrahubContext.init(
        branch=default_branch, account=AccountSession(account_id=str(uuid4()), auth_type=AuthType.NONE)
    )

    with staged_schemas_of_this_process(branch_names=[DELETED_BRANCH, KEPT_BRANCH]) as staged_schemas:
        kept_entry = staged_schemas.get(branch=KEPT_BRANCH)
        with override_dependency(build_database, lambda singleton=True: db, dependency_provider=dependency_provider):  # noqa: ARG005
            await delete_branch(branch=branch.name, context=context)
        entries_after = (staged_schemas.get(branch=DELETED_BRANCH), staged_schemas.get(branch=KEPT_BRANCH))

    assert kept_entry is not None
    assert entries_after == (None, kept_entry)
