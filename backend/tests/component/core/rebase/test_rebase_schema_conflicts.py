"""The rebase of a branch that changed the same property of the schema as the default branch."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.diff.model.path import ConflictSelection
from infrahub.core.initialization import create_branch
from infrahub.core.registry import registry
from infrahub.core.schema_change.enums import SchemaChangeLeftOutReason, SchemaChangeStepDirection
from infrahub.core.schema_change.factory import build_rebase_application_repository
from infrahub.database.validation import verify_graph
from tests.component.core.agnostic_retirement.support import rebase_branch
from tests.component.core.merge.helpers import merge_branch
from tests.component.core.rebase.helpers import USER_ID
from tests.component.core.rebase.refused_rebase import (
    BranchEditor,
    rebase_and_read_refusal,
    select_conflicts,
    sentences_of_refusal,
)
from tests.helpers.schema_load import kind_definition

if TYPE_CHECKING:
    from fast_depends import Provider

    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase

NAME: dict[str, Any] = {"name": "name", "kind": "Text"}
COLOR: dict[str, Any] = {"name": "color", "kind": "Text", "optional": True}
LABEL_OF_THE_BRANCH = "Paint"
LABEL_OF_THE_DEFAULT_BRANCH = "Finish"


@dataclass(frozen=True)
class ConflictingBranch:
    """A branch that gave `color` of one kind another label than the default branch gave it."""

    name: str
    kind_name: str

    def color_with_label(self, label: str) -> dict[str, Any]:
        return kind_definition(self.kind_name, attributes=[{**COLOR, "label": label}])


SELECTING_BRANCH = ConflictingBranch(name="conflict-selected-for-the-branch", kind_name="Widget")
AGREEING_BRANCH = ConflictingBranch(name="value-of-the-default-branch-loaded", kind_name="Gadget")


def _color_label(branch: Branch, conflicting: ConflictingBranch) -> str | None:
    schema = registry.schema.get_schema_branch(name=branch.name)
    return schema.get(name=f"Testing{conflicting.kind_name}", duplicate=False).get_attribute(name="color").label


class TestRebaseWithASchemaConflict:
    """The tests share one database and run in order. Each branch changed a kind of its own, and its last test merges it."""

    @pytest.fixture(scope="class")
    async def branches(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, register_core_schema_db_scope_class: None
    ) -> dict[str, BranchEditor]:
        """The two branches, by their name."""
        default_branch = BranchEditor(db=db, branch=default_branch_scope_class)
        cases = (SELECTING_BRANCH, AGREEING_BRANCH)
        await default_branch.load(*[kind_definition(case.kind_name, attributes=[NAME, COLOR]) for case in cases])
        branches = {
            case.name: BranchEditor(db=db, branch=await create_branch(db=db, branch_name=case.name)) for case in cases
        }
        for case in cases:
            await branches[case.name].load(case.color_with_label(LABEL_OF_THE_BRANCH))
        await default_branch.load(*[case.color_with_label(LABEL_OF_THE_DEFAULT_BRANCH) for case in cases])
        return branches

    async def _rebase(
        self, db: InfrahubDatabase, default_branch: Branch, branch: BranchEditor, dependency_provider: Provider
    ) -> Branch:
        rebased = await rebase_branch(
            db=db, default_branch=default_branch, branch=branch.branch, dependency_provider=dependency_provider
        )
        assert rebased.branched_from != branch.branch.branched_from
        return rebased

    @pytest.mark.parametrize("conflicting", [SELECTING_BRANCH, AGREEING_BRANCH], ids=lambda case: case.name)
    async def test_conflict_with_no_selection_refuses_the_rebase(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        branches: dict[str, BranchEditor],
        dependency_provider: Provider,
        conflicting: ConflictingBranch,
    ) -> None:
        refusal = await rebase_and_read_refusal(
            db=db,
            default_branch=default_branch_scope_class,
            branch_name=conflicting.name,
            dependency_provider=dependency_provider,
        )

        assert sentences_of_refusal(refusal) == {
            f"The conflict on the property 'label' of the attribute 'color' of 'Testing{conflicting.kind_name}' is not "
            "resolved. Resolve this conflict in favor of the branch, in a proposed change or with the ResolveDiffConflict "
            "mutation, or update the schema so that both branches agree. Then rebase the branch again."
        }

    async def test_conflict_selected_for_the_default_branch_refuses_the_rebase(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        branches: dict[str, BranchEditor],
        dependency_provider: Provider,
    ) -> None:
        branch = branches[SELECTING_BRANCH.name].branch
        [conflict_path] = await select_conflicts(
            db=db,
            default_branch=default_branch_scope_class,
            branch=branch,
            selection=ConflictSelection.BASE_BRANCH,
        )

        refusal = await rebase_and_read_refusal(
            db=db,
            default_branch=default_branch_scope_class,
            branch_name=branch.name,
            dependency_provider=dependency_provider,
        )

        color_id = (
            registry.schema.get_schema_branch(name=branch.name)
            .get(name=f"Testing{SELECTING_BRANCH.kind_name}", duplicate=False)
            .get_attribute(name="color")
            .get_id()
        )
        assert conflict_path == f"data/{color_id}/label/value"
        assert refusal == (
            f"Branch {branch.name} contains conflicts with the default branch that must be addressed before rebasing. "
            "Resolve these conflicts in favor of the branch, in a proposed change or with the ResolveDiffConflict "
            f"mutation, or update the data so that both branches agree: {conflict_path}."
        )

    async def test_conflict_selected_for_the_branch_leaves_out_the_operation_of_the_default_branch(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        branches: dict[str, BranchEditor],
        dependency_provider: Provider,
    ) -> None:
        """The branch keeps its value, and a merge of the branch gives that value to the default branch."""
        branch = branches[SELECTING_BRANCH.name]
        await select_conflicts(
            db=db,
            default_branch=default_branch_scope_class,
            branch=branch.branch,
            selection=ConflictSelection.DIFF_BRANCH,
        )

        rebased = await self._rebase(
            db=db, default_branch=default_branch_scope_class, branch=branch, dependency_provider=dependency_provider
        )

        assert _color_label(branch=rebased, conflicting=SELECTING_BRANCH) == LABEL_OF_THE_BRANCH
        assert _color_label(branch=rebased, conflicting=AGREEING_BRANCH) == LABEL_OF_THE_DEFAULT_BRANCH
        application = await build_rebase_application_repository(db=db).get_latest_merge_application(branch=rebased.name)
        assert application is not None
        assert [
            (
                step.direction,
                [
                    (
                        left_out.operation.kind,
                        left_out.operation.element_name,
                        left_out.operation.property_name,
                        left_out.reason,
                    )
                    for left_out in step.left_out_operations
                ],
            )
            for step in application.steps
        ] == [
            (
                SchemaChangeStepDirection.DEFAULT_ON_BRANCH,
                [
                    (
                        f"Testing{SELECTING_BRANCH.kind_name}",
                        "color",
                        "label",
                        SchemaChangeLeftOutReason.CONFLICT_RESOLVED_FOR_BRANCH,
                    )
                ],
            ),
            (SchemaChangeStepDirection.BRANCH_ON_DEFAULT, []),
        ]
        await merge_branch(
            db=db,
            branch=rebased,
            default_branch=default_branch_scope_class,
            dependency_provider=dependency_provider,
            user_id=USER_ID,
        )
        assert _color_label(branch=default_branch_scope_class, conflicting=SELECTING_BRANCH) == LABEL_OF_THE_BRANCH

    async def test_rebase_is_accepted_once_the_value_of_the_default_branch_is_loaded_on_the_branch(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        branches: dict[str, BranchEditor],
        dependency_provider: Provider,
    ) -> None:
        """The default branch keeps its value after a merge of the branch."""
        branch = branches[AGREEING_BRANCH.name]
        await branch.load(AGREEING_BRANCH.color_with_label(LABEL_OF_THE_DEFAULT_BRANCH))

        rebased = await self._rebase(
            db=db, default_branch=default_branch_scope_class, branch=branch, dependency_provider=dependency_provider
        )

        assert _color_label(branch=rebased, conflicting=AGREEING_BRANCH) == LABEL_OF_THE_DEFAULT_BRANCH
        await merge_branch(
            db=db,
            branch=rebased,
            default_branch=default_branch_scope_class,
            dependency_provider=dependency_provider,
            user_id=USER_ID,
        )
        assert (
            _color_label(branch=default_branch_scope_class, conflicting=AGREEING_BRANCH) == LABEL_OF_THE_DEFAULT_BRANCH
        )

    async def test_graph_is_valid(self, db: InfrahubDatabase, branches: dict[str, BranchEditor]) -> None:
        await verify_graph(db=db)
