"""The rebases that Infrahub refuses before any write, and the changes after which it accepts them."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.constants import InfrahubKind
from infrahub.core.diff.model.path import ConflictSelection
from infrahub.core.initialization import create_branch
from infrahub.core.node.resource_manager.number_pool import CoreNumberPool
from infrahub.core.registry import registry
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
from tests.helpers.ownership import read_owners, set_owners
from tests.helpers.schema_load import kind_definition
from tests.node_creation import create_and_save

if TYPE_CHECKING:
    from collections.abc import Callable

    from fast_depends import Provider

    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase

    type Definition = Callable[[BranchEditor], dict[str, Any]]
    """Returns the definition of a kind to load on a branch."""

NAME: dict[str, Any] = {"name": "name", "kind": "Text"}
COLOR: dict[str, Any] = {"name": "color", "kind": "Text", "optional": True}
CODE: dict[str, Any] = {"name": "code", "kind": "Text", "optional": True}
SERIAL: dict[str, Any] = {"name": "serial", "kind": "Text", "optional": True}
TAGS: dict[str, Any] = {"name": "tags", "peer": "TestingTag", "cardinality": "many", "optional": True}
RAILS: dict[str, Any] = {"name": "rails", "peer": "TestingRail", "cardinality": "many", "optional": True}
CHAINS: dict[str, Any] = {"name": "chains", "peer": "TestingChain", "cardinality": "many", "optional": True}
COUNTER: dict[str, Any] = {
    "name": "counter",
    "kind": "NumberPool",
    "read_only": True,
    "parameters": {"start_range": 1, "end_range": 100},
}
MAX_COLOR_LENGTH = 5

CORRECTED_BRANCH = "corrected"
NODES_BRANCH = "nodes-of-renamed-kinds"
NEW_BRANCH = "made-again-after-the-renames"
RENAMED_ON_DEFAULT_BRANCH = "values-of-fields-renamed-on-the-default-branch"
RENAMED_ON_BRANCH = "fields-renamed-on-the-branch"
REMOVED_BRANCH = "removed-elements"
CONSTRAINT_BRANCH = "node-that-breaks-a-constraint"
REMOVED_PATH_BRANCH = "human-friendly-id-that-names-a-removed-attribute"

WITHOUT_THE_RENAME = "Make the branch's changes again on a new branch without the rename."
AFTER_THE_RENAME = "Make the branch's changes again on a new branch created after the rename."


def _absent(element: dict[str, Any]) -> dict[str, Any]:
    return {**element, "state": "absent"}


@dataclass(frozen=True, kw_only=True)
class CorrectedChangeCase:
    """A schema change that refuses the rebase until the user corrects it, on the branch or on the default branch."""

    name: str
    change: Definition
    refusal: str
    correction: Definition
    is_corrected_on_default_branch: bool = False


CORRECTED_CHANGE_CASES = [
    CorrectedChangeCase(
        name="attribute-that-the-branch-removed-and-the-default-branch-changed",
        change=lambda _: kind_definition("Fan", attributes=[_absent(COLOR)]),
        refusal=(
            "The branch removed the attribute 'color' of 'TestingFan', which the default branch changed. Remove it on the "
            "default branch as well, or make the branch's changes again on a new branch without the removal."
        ),
        correction=lambda _: kind_definition("Fan", attributes=[_absent(COLOR)]),
        is_corrected_on_default_branch=True,
    ),
    CorrectedChangeCase(
        name="attribute-that-both-branches-added",
        change=lambda _: kind_definition("Valve", attributes=[SERIAL]),
        refusal=(
            "Both branches added the attribute 'serial' of 'TestingValve'. Remove it on the branch, or rename it on the "
            "branch."
        ),
        correction=lambda branch: branch.renamed_attribute("Valve", SERIAL, "tag_number"),
    ),
    CorrectedChangeCase(
        name="relationship-that-both-branches-added",
        change=lambda _: kind_definition("Pump", relationships=[TAGS]),
        refusal="Both branches added the relationship 'tags' of 'TestingPump'. Remove it on the branch.",
        correction=lambda _: kind_definition("Pump", relationships=[_absent(TAGS)]),
    ),
    CorrectedChangeCase(
        name="attribute-added-under-the-name-that-the-default-branch-gave-another-one",
        change=lambda _: kind_definition("Motor", attributes=[SERIAL]),
        refusal=(
            "The branch added the attribute 'serial' of 'TestingMotor', and the default branch renamed the attribute "
            "'color' of 'TestingMotor' to 'serial'. Remove 'serial' on the branch, or rename it on the branch."
        ),
        correction=lambda _: kind_definition("Motor", attributes=[_absent(SERIAL)]),
    ),
    CorrectedChangeCase(
        name="kind-that-both-branches-added-with-different-values",
        change=lambda _: kind_definition("Sensor", attributes=[NAME], label="Probe"),
        refusal=(
            "Both branches added the kind 'TestingSensor' with different values of: label. Set the same values on the "
            "branch, or rename the kind on the branch."
        ),
        correction=lambda _: kind_definition("Sensor", label="Detector"),
    ),
    CorrectedChangeCase(
        name="attribute-that-the-default-branch-removed-and-the-branch-changed",
        change=lambda _: kind_definition("Gauge", attributes=[{**COLOR, "label": "Dial color"}]),
        refusal=(
            "The default branch removed the attribute 'color' of 'TestingGauge', which the branch changed. Remove it on "
            "the branch as well."
        ),
        correction=lambda _: kind_definition("Gauge", attributes=[_absent(COLOR)]),
    ),
    CorrectedChangeCase(
        name="relationship-added-on-the-branch-to-a-kind-that-the-default-branch-renamed",
        change=lambda _: kind_definition("Holder", relationships=[RAILS]),
        refusal=(
            "The relationship 'rails' of 'TestingHolder' refers to the kind 'TestingRail', which the default branch "
            "renamed to 'TestingTrack'. Remove the relationship on the branch, or make the branch's changes again on a "
            "new branch created after the rename."
        ),
        correction=lambda _: kind_definition("Holder", relationships=[_absent(RAILS)]),
    ),
]


@dataclass(frozen=True, kw_only=True)
class NewBranchCase:
    """Schema changes that no later change of the branch corrects, so the refusal tells the user to make a new branch."""

    name: str
    """The name of the branch, which holds these schema changes only."""

    changes: tuple[Definition, ...]
    refusal: str


NEW_BRANCH_CASES = [
    NewBranchCase(
        name="attribute-that-both-branches-renamed",
        changes=(lambda branch: branch.renamed_attribute("Gear", COLOR, "shade"),),
        refusal=(
            "Both branches renamed the attribute 'color' of 'TestingGear': the branch to 'shade', the default branch to "
            f"'paint'. {WITHOUT_THE_RENAME}"
        ),
    ),
    NewBranchCase(
        name="kind-that-both-branches-renamed-alike",
        changes=(lambda branch: branch.renamed_kind("Bolt", "Screw"),),
        refusal=f"Both branches renamed the kind 'TestingBolt' to 'TestingScrew'. {WITHOUT_THE_RENAME}",
    ),
    NewBranchCase(
        name="attribute-renamed-to-a-name-that-was-in-use-when-it-was-added",
        changes=(
            lambda _: kind_definition("Tank", attributes=[SERIAL]),
            lambda branch: branch.renamed_attribute("Tank", CODE, "old_code"),
            lambda branch: branch.renamed_attribute("Tank", SERIAL, "code"),
        ),
        refusal=(
            "The branch added the attribute 'serial' of 'TestingTank' while it still had the attribute 'code' of "
            "'TestingTank', then renamed 'serial' to 'code'. Make the branch's changes again on a new branch, and rename "
            "or remove 'code' before adding 'serial'."
        ),
    ),
    NewBranchCase(
        name="attribute-renamed-in-a-kind-that-the-default-branch-renamed",
        changes=(lambda branch: branch.renamed_attribute("Pipe", COLOR, "paint"),),
        refusal=(
            "The branch renamed the attribute 'color' of 'TestingPipe' to 'paint', and the default branch renamed the "
            f"kind 'TestingPipe' to 'TestingDuct'. {WITHOUT_THE_RENAME}"
        ),
    ),
    NewBranchCase(
        name="number-pool-attribute-added-to-a-kind-that-the-default-branch-renamed",
        changes=(lambda _: kind_definition("Rope", attributes=[COUNTER]),),
        refusal=(
            "The branch added the NumberPool attribute 'counter' to the kind 'TestingRope', which the default branch "
            f"renamed to 'TestingCord'. {AFTER_THE_RENAME}"
        ),
    ),
    NewBranchCase(
        name="kind-that-the-branch-renamed-and-the-default-branch-refers-to",
        changes=(lambda branch: branch.renamed_kind("Chain", "Link"),),
        refusal=(
            "The relationship 'chains' of 'TestingHook' refers to the kind 'TestingChain', which the branch renamed to "
            f"'TestingLink'. {WITHOUT_THE_RENAME}"
        ),
    ),
]


@dataclass(frozen=True)
class RefusedBranches:
    default_branch: BranchEditor
    branches: dict[str, BranchEditor]
    ids: dict[str, str]
    """The ID of each node, by its name."""


async def _create_nodes(db: InfrahubDatabase, default_branch: Branch) -> dict[str, str]:
    """Create the nodes that a branch or the default branch changes, and return the ID of each one by its name."""
    ids: dict[str, str] = {}

    async def create(kind: str, name: str, **values: Any) -> None:
        node = await create_and_save(db=db, branch=default_branch, schema=f"Testing{kind}", name=name, **values)
        ids[name] = node.id

    for name in ("blue", "green"):
        await create("Tag", name)
    for name in ("plate-deleted", "plate-with-another-tag", "plate-with-an-owner", "plate-with-another-name"):
        await create("Plate", name, tags=[ids["blue"]])
    await create("Plate", "plate-deleted-with-no-tag")
    for name in ("lamp-deleted", "lamp-with-another-tag", "lamp-with-another-name"):
        await create("Lamp", name, tags=[ids["blue"]])
    await create("Disc", "disc")
    await create("Lever", "lever")
    for kind in ("Card", "Badge", "Cable", "Crate", "Box"):
        await create(kind, kind.lower(), color="gray", tags=[ids["blue"]])
    return ids


async def _change_nodes_on_the_branches(db: InfrahubDatabase, refused: RefusedBranches) -> None:
    ids = refused.ids
    nodes_branch = refused.branches[NODES_BRANCH]
    await nodes_branch.delete(ids["plate-deleted"])
    await nodes_branch.delete(ids["plate-deleted-with-no-tag"])
    await nodes_branch.set_peers(ids["plate-with-another-tag"], "tags", [ids["green"]])
    await set_owners(db=db, branch=nodes_branch.branch, node_id=ids["plate-with-an-owner"], owner_ids=(ids["green"],))
    await nodes_branch.set_value(ids["plate-with-another-name"], "name", "plate-renamed")

    for branch_name, node_name in ((RENAMED_ON_DEFAULT_BRANCH, "card"), (RENAMED_ON_BRANCH, "badge")):
        await refused.branches[branch_name].set_value(ids[node_name], "color", "red")
    await refused.branches[RENAMED_ON_DEFAULT_BRANCH].set_peers(ids["card"], "tags", [ids["green"]])
    for node_name in ("cable", "crate"):
        await refused.branches[REMOVED_BRANCH].set_value(ids[node_name], "color", "red")
    await create_and_save(
        db=db, branch=refused.branches[CONSTRAINT_BRANCH].branch, schema="TestingPort", name="port", color="turquoise"
    )


async def _change_the_schema_of_the_branches(branches: dict[str, BranchEditor]) -> None:
    """Load each schema change on its branch, in a load of its own, so that each one has a step of its own."""
    for case in CORRECTED_CHANGE_CASES:
        await branches[CORRECTED_BRANCH].load(case.change(branches[CORRECTED_BRANCH]))
    for new_branch_case in NEW_BRANCH_CASES:
        branch = branches[new_branch_case.name]
        for change in new_branch_case.changes:
            await branch.load(change(branch))
    nodes_branch = branches[NODES_BRANCH]
    await nodes_branch.load(kind_definition("Disc", attributes=[SERIAL]))
    await nodes_branch.load(nodes_branch.renamed_kind("Lamp", "Light"))
    await nodes_branch.load(nodes_branch.renamed_kind("Lever", "Handle"))
    renaming_branch = branches[RENAMED_ON_BRANCH]
    await renaming_branch.load(renaming_branch.renamed_attribute("Badge", COLOR, "paint"))
    await renaming_branch.load(renaming_branch.renamed_relationship("Badge", TAGS, "markers"))
    await branches[REMOVED_BRANCH].load(kind_definition("Box", state="absent"))
    await branches[REMOVED_PATH_BRANCH].load(
        kind_definition("Filter", human_friendly_id=["name__value", "color__value"])
    )


async def _change_the_default_branch(default_branch: BranchEditor, ids: dict[str, str]) -> None:
    await default_branch.delete(ids["lamp-deleted"])
    await default_branch.set_peers(ids["lamp-with-another-tag"], "tags", [ids["green"]])
    await default_branch.set_value(ids["lamp-with-another-name"], "name", "lamp-renamed")
    await default_branch.set_value(ids["badge"], "color", "black")
    await default_branch.set_peers(ids["badge"], "tags", [ids["green"]])
    await default_branch.set_value(ids["box"], "color", "black")
    await default_branch.load(kind_definition("Fan", attributes=[{**COLOR, "label": "Blade color"}]))
    await default_branch.load(
        kind_definition("Valve", attributes=[SERIAL]),
        kind_definition("Pump", relationships=[TAGS]),
        default_branch.renamed_attribute("Motor", COLOR, "serial"),
        kind_definition("Sensor", attributes=[NAME], label="Detector"),
        kind_definition("Gauge", attributes=[_absent(COLOR)]),
        kind_definition("Filter", attributes=[_absent(COLOR)]),
        default_branch.renamed_kind("Rail", "Track"),
        default_branch.renamed_attribute("Gear", COLOR, "paint"),
        default_branch.renamed_kind("Bolt", "Screw"),
        kind_definition("Tank", attributes=[SERIAL]),
        default_branch.renamed_kind("Pipe", "Duct"),
        default_branch.renamed_kind("Rope", "Cord"),
        kind_definition("Hook", relationships=[CHAINS]),
        default_branch.renamed_kind("Plate", "Panel"),
        default_branch.renamed_kind("Disc", "Ring"),
        kind_definition("Lever", attributes=[SERIAL]),
        default_branch.renamed_attribute("Card", COLOR, "paint"),
        kind_definition("Cable", attributes=[_absent(COLOR)]),
        kind_definition("Crate", state="absent"),
        kind_definition("Port", attributes=[{**COLOR, "parameters": {"max_length": MAX_COLOR_LENGTH}}]),
    )
    await default_branch.load(default_branch.renamed_relationship("Card", TAGS, "markers"))


class TestRefusedRebases:
    """The tests share one database, and each group of tests rebases a branch of its own, in the order of the tests.

    Each branch and the default branch changed the same kinds. The last tests change the default branch.
    """

    @pytest.fixture(scope="class")
    async def refused(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, register_core_schema_db_scope_class: None
    ) -> RefusedBranches:
        registry.node[InfrahubKind.NUMBERPOOL] = CoreNumberPool
        default_branch = BranchEditor(db=db, branch=default_branch_scope_class)
        await default_branch.load(
            *[
                kind_definition(name, attributes=[NAME])
                for name in ("Tag", "Valve", "Pump", "Rail", "Holder", "Bolt", "Rope", "Chain", "Hook", "Disc", "Lever")
            ],
            *[
                kind_definition(name, attributes=[NAME, COLOR])
                for name in ("Motor", "Gauge", "Fan", "Gear", "Pipe", "Filter", "Port")
            ],
            kind_definition("Tank", attributes=[NAME, CODE]),
            *[
                kind_definition(name, attributes=[NAME, COLOR], relationships=[TAGS])
                for name in ("Plate", "Lamp", "Card", "Badge", "Cable", "Crate", "Box")
            ],
        )
        ids = await _create_nodes(db=db, default_branch=default_branch.branch)
        branch_names = [
            CORRECTED_BRANCH,
            *[case.name for case in NEW_BRANCH_CASES],
            NODES_BRANCH,
            RENAMED_ON_DEFAULT_BRANCH,
            RENAMED_ON_BRANCH,
            REMOVED_BRANCH,
            CONSTRAINT_BRANCH,
            REMOVED_PATH_BRANCH,
        ]
        refused = RefusedBranches(
            default_branch=default_branch,
            branches={
                name: BranchEditor(db=db, branch=await create_branch(db=db, branch_name=name)) for name in branch_names
            },
            ids=ids,
        )
        await _change_nodes_on_the_branches(db=db, refused=refused)
        await _change_the_schema_of_the_branches(branches=refused.branches)
        await _change_the_default_branch(default_branch=default_branch, ids=ids)
        return refused

    async def _read_refusal(
        self, db: InfrahubDatabase, refused: RefusedBranches, branch_name: str, dependency_provider: Provider
    ) -> str:
        return await rebase_and_read_refusal(
            db=db,
            default_branch=refused.default_branch.branch,
            branch_name=branch_name,
            dependency_provider=dependency_provider,
        )

    async def _rebase(
        self, db: InfrahubDatabase, refused: RefusedBranches, branch_name: str, dependency_provider: Provider
    ) -> BranchEditor:
        """Rebase a branch, and return the editor of the rebased branch."""
        branch = await rebase_branch(
            db=db,
            default_branch=refused.default_branch.branch,
            branch=refused.branches[branch_name].branch,
            dependency_provider=dependency_provider,
        )
        assert branch.branched_from != refused.branches[branch_name].branch.branched_from
        return BranchEditor(db=db, branch=branch)

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in NEW_BRANCH_CASES])
    async def test_schema_change_that_needs_a_new_branch_refuses_the_rebase(
        self, db: InfrahubDatabase, refused: RefusedBranches, dependency_provider: Provider, case: NewBranchCase
    ) -> None:
        refusal = await self._read_refusal(
            db=db, refused=refused, branch_name=case.name, dependency_provider=dependency_provider
        )

        assert sentences_of_refusal(refusal) == {case.refusal}

    async def test_refusal_for_a_path_to_a_removed_attribute_names_what_the_user_does(
        self, db: InfrahubDatabase, refused: RefusedBranches, dependency_provider: Provider
    ) -> None:
        refusal = await self._read_refusal(
            db=db, refused=refused, branch_name=REMOVED_PATH_BRANCH, dependency_provider=dependency_provider
        )

        assert sentences_of_refusal(refusal) == {
            "TestingFilter.human_friendly_id: color__value is invalid on schema TestingFilter. Make the branch's changes "
            "again on a new branch, which starts with the current schema of the default branch."
        }

    async def test_changed_node_of_a_kind_that_the_other_branch_renamed_refuses_the_rebase(
        self, db: InfrahubDatabase, refused: RefusedBranches, dependency_provider: Provider
    ) -> None:
        """A node of which only the value of an attribute changed is not counted."""

        def nodes(*names: str) -> str:
            return f"({', '.join(sorted(refused.ids[name] for name in names))})"

        changes_of_the_branch = (
            "it deleted them, added or removed an attribute, changed their peers, owners or sources, or changed the "
            "nodes that have them as an owner or a source"
        )
        plates = nodes("plate-deleted", "plate-deleted-with-no-tag", "plate-with-another-tag", "plate-with-an-owner")
        changes_of_the_default_branch = "the default branch deleted, added an attribute to or changed the peers of"

        refusal = await self._read_refusal(
            db=db, refused=refused, branch_name=NODES_BRANCH, dependency_provider=dependency_provider
        )

        assert sentences_of_refusal(refusal) == {
            "The default branch renamed the kind 'TestingDisc' to 'TestingRing', and the branch changed 1 node of that "
            f"kind {nodes('disc')}: {changes_of_the_branch}. {AFTER_THE_RENAME}",
            "The default branch renamed the kind 'TestingPlate' to 'TestingPanel', and the branch changed 4 nodes of "
            f"that kind {plates}: {changes_of_the_branch}. {AFTER_THE_RENAME}",
            f"The branch renamed the kind 'TestingLamp' to 'TestingLight', and {changes_of_the_default_branch} 2 nodes "
            f"of that kind {nodes('lamp-deleted', 'lamp-with-another-tag')}. {WITHOUT_THE_RENAME}",
            f"The branch renamed the kind 'TestingLever' to 'TestingHandle', and {changes_of_the_default_branch} 1 node "
            f"of that kind {nodes('lever')}. {WITHOUT_THE_RENAME}",
        }

    async def test_rebase_is_accepted_for_a_new_branch_on_which_the_user_made_the_changes_again(
        self, db: InfrahubDatabase, refused: RefusedBranches, dependency_provider: Provider
    ) -> None:
        ids = refused.ids
        branch = BranchEditor(db=db, branch=await create_branch(db=db, branch_name=NEW_BRANCH))
        refused.branches[NEW_BRANCH] = branch
        await branch.load(
            kind_definition("Cord", attributes=[COUNTER]),
            kind_definition("Ring", attributes=[SERIAL]),
            kind_definition("Filter", human_friendly_id=["name__value"]),
        )
        await branch.load(branch.renamed_attribute("Tank", CODE, "old_code"))
        await branch.load(branch.renamed_attribute("Tank", SERIAL, "code"))
        await branch.delete(ids["plate-deleted"])
        await branch.set_peers(ids["plate-with-another-tag"], "tags", [ids["green"]])
        await set_owners(db=db, branch=branch.branch, node_id=ids["plate-with-an-owner"], owner_ids=(ids["green"],))
        await refused.default_branch.load(kind_definition("Panel", attributes=[SERIAL]))

        rebased = await self._rebase(
            db=db, refused=refused, branch_name=NEW_BRANCH, dependency_provider=dependency_provider
        )

        schema = registry.schema.get_schema_branch(name=NEW_BRANCH)
        assert {
            kind: sorted(schema.get(name=f"Testing{kind}", duplicate=False).attribute_names)
            for kind in ("Cord", "Panel", "Ring", "Tank")
        } == {
            "Cord": ["counter", "name"],
            "Panel": ["color", "name", "serial"],
            "Ring": ["name", "serial"],
            "Tank": ["code", "name", "old_code"],
        }
        assert schema.get(name="TestingFilter", duplicate=False).human_friendly_id == ["name__value"]
        assert await rebased.read_peers(ids["plate-with-another-tag"], "tags") == [ids["green"]]
        assert await read_owners(db=db, branch=rebased.branch, node_id=ids["plate-with-an-owner"]) == (ids["green"],)

    async def test_value_changed_on_the_branch_of_a_field_that_the_default_branch_renamed_refuses_the_rebase(
        self, db: InfrahubDatabase, refused: RefusedBranches, dependency_provider: Provider
    ) -> None:
        """The diff holds no conflict on such a field, so there is no side that a user can select."""
        branch = refused.branches[RENAMED_ON_DEFAULT_BRANCH]
        card_id = refused.ids["card"]
        assert (
            await select_conflicts(
                db=db,
                default_branch=refused.default_branch.branch,
                branch=branch.branch,
                selection=ConflictSelection.DIFF_BRANCH,
            )
            == []
        )

        refusal = await self._read_refusal(
            db=db, refused=refused, branch_name=RENAMED_ON_DEFAULT_BRANCH, dependency_provider=dependency_provider
        )

        assert sentences_of_refusal(refusal) == {
            f"The default branch renamed the {element} '{name}' of 'TestingCard' to '{new_name}', and the branch changed "
            f"its value on 1 node ({card_id}). Set the value of '{name}' on the branch back to its value when the branch "
            "was created or last rebased, rebase the branch, then set the value again under the name "
            f"'{new_name}'."
            for element, name, new_name in (("attribute", "color", "paint"), ("relationship", "tags", "markers"))
        }

    async def test_value_set_back_before_the_rebase_can_be_set_again_under_the_new_name_of_the_field(
        self, db: InfrahubDatabase, refused: RefusedBranches, dependency_provider: Provider
    ) -> None:
        ids = refused.ids
        branch = refused.branches[RENAMED_ON_DEFAULT_BRANCH]
        await branch.set_value(ids["card"], "color", "gray")
        await branch.set_peers(ids["card"], "tags", [ids["blue"]])

        rebased = await self._rebase(
            db=db, refused=refused, branch_name=RENAMED_ON_DEFAULT_BRANCH, dependency_provider=dependency_provider
        )

        assert await rebased.read_value(ids["card"], "paint") == "gray"
        assert await rebased.read_peers(ids["card"], "markers") == [ids["blue"]]
        await rebased.set_value(ids["card"], "paint", "red")
        await rebased.set_peers(ids["card"], "markers", [ids["green"]])
        assert await rebased.read_value(ids["card"], "paint") == "red"
        assert await rebased.read_peers(ids["card"], "markers") == [ids["green"]]

    @pytest.mark.parametrize("selection", [None, ConflictSelection.BASE_BRANCH, ConflictSelection.DIFF_BRANCH])
    async def test_removed_field_or_kind_that_the_other_branch_gave_a_value_refuses_the_rebase_whatever_the_selection(
        self,
        db: InfrahubDatabase,
        refused: RefusedBranches,
        dependency_provider: Provider,
        selection: ConflictSelection | None,
    ) -> None:
        """The default branch removed an attribute and a kind that has a relationship, and the branch removed such a kind."""
        ids = refused.ids
        conflict_paths = sorted([f"data/{ids['cable']}/color/value", f"data/{ids['crate']}", f"data/{ids['box']}"])
        assert (
            await select_conflicts(
                db=db,
                default_branch=refused.default_branch.branch,
                branch=refused.branches[REMOVED_BRANCH].branch,
                selection=selection,
            )
            == conflict_paths
        )

        refusal = await self._read_refusal(
            db=db, refused=refused, branch_name=REMOVED_BRANCH, dependency_provider=dependency_provider
        )

        assert refusal == (
            f"Branch {REMOVED_BRANCH} contains conflicts with the default branch that must be addressed before rebasing. "
            f"Update the data so that both branches agree on these conflicts: {', '.join(conflict_paths)}."
        )

    async def test_rebase_is_accepted_once_both_branches_agree_on_the_removed_field_and_the_removed_kinds(
        self, db: InfrahubDatabase, refused: RefusedBranches, dependency_provider: Provider
    ) -> None:
        ids = refused.ids
        await refused.branches[REMOVED_BRANCH].set_value(ids["cable"], "color", "gray")
        await refused.branches[REMOVED_BRANCH].delete(ids["crate"])
        await refused.default_branch.delete(ids["box"])

        await self._rebase(db=db, refused=refused, branch_name=REMOVED_BRANCH, dependency_provider=dependency_provider)

        schema = registry.schema.get_schema_branch(name=REMOVED_BRANCH)
        assert schema.get(name="TestingCable", duplicate=False).attribute_names == ["name"]
        assert [kind for kind in ("TestingCrate", "TestingBox") if schema.has(name=kind)] == []

    async def test_node_that_breaks_a_constraint_that_the_default_branch_added_refuses_the_rebase(
        self, db: InfrahubDatabase, refused: RefusedBranches, dependency_provider: Provider
    ) -> None:
        refusal = await self._read_refusal(
            db=db, refused=refused, branch_name=CONSTRAINT_BRANCH, dependency_provider=dependency_provider
        )

        assert sentences_of_refusal(refusal) == {
            "Cannot rebase because data constraints failed.",
            *[
                f"The validation {constraint} of the attribute 'color' of 'TestingPort' failed for 1 object."
                for constraint in (
                    "attribute.kind.update",
                    "attribute.max_length.update",
                    "attribute.parameters.max_length.update",
                )
            ],
            "Fix the objects that fail these validations, and rebase the branch again.",
        }

    async def test_rebase_is_accepted_once_the_node_meets_the_constraint(
        self, db: InfrahubDatabase, refused: RefusedBranches, dependency_provider: Provider
    ) -> None:
        branch = refused.branches[CONSTRAINT_BRANCH]
        [port] = await registry.manager.query(db=db, schema="TestingPort", branch=branch.branch)
        await branch.set_value(port.id, "color", "teal")

        rebased = await self._rebase(
            db=db, refused=refused, branch_name=CONSTRAINT_BRANCH, dependency_provider=dependency_provider
        )

        assert await rebased.read_value(port.id, "color") == "teal"

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in CORRECTED_CHANGE_CASES])
    async def test_schema_change_refuses_the_rebase_until_the_user_corrects_it(
        self, db: InfrahubDatabase, refused: RefusedBranches, dependency_provider: Provider, case: CorrectedChangeCase
    ) -> None:
        """A rebase names the first refused schema change of each branch, so each case leaves its own one corrected."""
        refusal = await self._read_refusal(
            db=db, refused=refused, branch_name=CORRECTED_BRANCH, dependency_provider=dependency_provider
        )

        assert case.refusal in sentences_of_refusal(refusal)
        corrected = (
            refused.default_branch if case.is_corrected_on_default_branch else refused.branches[CORRECTED_BRANCH]
        )
        await corrected.load(case.correction(corrected))

    async def test_rebase_is_accepted_once_every_schema_change_is_corrected(
        self, db: InfrahubDatabase, refused: RefusedBranches, dependency_provider: Provider
    ) -> None:
        await self._rebase(
            db=db, refused=refused, branch_name=CORRECTED_BRANCH, dependency_provider=dependency_provider
        )

        schema = registry.schema.get_schema_branch(name=CORRECTED_BRANCH)
        assert {
            kind: sorted(schema.get(name=f"Testing{kind}", duplicate=False).attribute_names)
            for kind in ("Fan", "Valve", "Motor", "Gauge")
        } == {
            "Fan": ["name"],
            "Valve": ["name", "serial", "tag_number"],
            "Motor": ["name", "serial"],
            "Gauge": ["name"],
        }
        assert schema.get(name="TestingSensor", duplicate=False).label == "Detector"
        assert "tags" in schema.get(name="TestingPump", duplicate=False).relationship_names
        assert "rails" not in schema.get(name="TestingHolder", duplicate=False).relationship_names

    @pytest.mark.parametrize("selection", [None, ConflictSelection.BASE_BRANCH])
    async def test_value_changed_on_the_default_branch_of_an_attribute_that_the_branch_renamed_refuses_the_rebase(
        self,
        db: InfrahubDatabase,
        refused: RefusedBranches,
        dependency_provider: Provider,
        selection: ConflictSelection | None,
    ) -> None:
        """The diff holds no conflict on the peers of the relationship, which the branch renamed too."""
        conflict_path = f"data/{refused.ids['badge']}/color/value"
        assert await select_conflicts(
            db=db,
            default_branch=refused.default_branch.branch,
            branch=refused.branches[RENAMED_ON_BRANCH].branch,
            selection=selection,
        ) == [conflict_path]

        refusal = await self._read_refusal(
            db=db, refused=refused, branch_name=RENAMED_ON_BRANCH, dependency_provider=dependency_provider
        )

        assert refusal == (
            f"Branch {RENAMED_ON_BRANCH} contains conflicts with the default branch that must be addressed before "
            "rebasing. Resolve these conflicts in favor of the branch, in a proposed change or with the "
            "ResolveDiffConflict mutation, or update the data so that both branches agree: "
            f"{conflict_path}."
        )

    async def test_conflict_resolved_for_the_branch_gives_its_value_to_the_renamed_attribute_in_the_rebase_and_the_merge(
        self, db: InfrahubDatabase, refused: RefusedBranches, dependency_provider: Provider
    ) -> None:
        """The peers that the default branch changed are those of the renamed relationship."""
        ids = refused.ids
        await select_conflicts(
            db=db,
            default_branch=refused.default_branch.branch,
            branch=refused.branches[RENAMED_ON_BRANCH].branch,
            selection=ConflictSelection.DIFF_BRANCH,
        )

        rebased = await self._rebase(
            db=db, refused=refused, branch_name=RENAMED_ON_BRANCH, dependency_provider=dependency_provider
        )

        assert await rebased.read_value(ids["badge"], "paint") == "red"
        assert await rebased.read_peers(ids["badge"], "markers") == [ids["green"]]
        await merge_branch(
            db=db,
            branch=rebased.branch,
            default_branch=refused.default_branch.branch,
            dependency_provider=dependency_provider,
            user_id=USER_ID,
        )
        assert await refused.default_branch.read_value(ids["badge"], "paint") == "red"
        assert await refused.default_branch.read_peers(ids["badge"], "markers") == [ids["green"]]

    async def test_graph_is_valid(self, db: InfrahubDatabase, refused: RefusedBranches) -> None:
        await verify_graph(db=db)
