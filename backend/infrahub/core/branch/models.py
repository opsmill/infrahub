from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any, Self

from pydantic import Field, field_validator

from infrahub.core.branch.enums import TERMINAL_BRANCH_STATUSES, BranchStatus
from infrahub.core.branch.filters import BranchListFilters
from infrahub.core.constants import GLOBAL_BRANCH_NAME, SYSTEM_USER_ID
from infrahub.core.graph import GRAPH_VERSION
from infrahub.core.models import SchemaBranchHash  # noqa: TC001
from infrahub.core.node.standard import StandardNode, StandardNodeOrdering
from infrahub.core.query import Query, QueryType
from infrahub.core.query.branch import BranchNodeGetListQuery, BranchUpdateQuery, RebaseBranchQuery
from infrahub.core.registry import registry
from infrahub.core.timestamp import Timestamp, current_timestamp
from infrahub.exceptions import BranchNotFoundError, Error, InitializationError, ValidationError

if TYPE_CHECKING:
    from infrahub.database import InfrahubDatabase


class Branch(StandardNode):
    name: str = Field(
        max_length=250, min_length=3, description="Name of the branch (git ref standard)", validate_default=True
    )
    status: BranchStatus = BranchStatus.OPEN
    description: str = ""
    origin_branch: str = "main"
    branched_from: str | None = Field(default=None, validate_default=True)
    hierarchy_level: int = 2
    is_default: bool = False
    is_global: bool = False
    is_protected: bool = False
    sync_with_git: bool = Field(
        default=True,
        description="Indicate if the branch should be extended to Git and if Infrahub should merge the branch in Git as part of a proposed change",
    )
    is_isolated: bool = True
    schema_changed_at: str | None = None
    schema_hash: SchemaBranchHash | None = None
    graph_version: int | None = None
    merge_started_at: str | None = None
    pre_merge_destination_schema_changed_at: str | None = None
    rebase_started_at: str | None = None
    """The time at which a worker started a rebase of the branch. Null when no rebase runs or stopped."""

    status_before_rebase: BranchStatus | None = None
    """The status of the branch before that rebase: `OPEN`, `NEED_REBASE` or `NEED_UPGRADE_REBASE`. Null when `rebase_started_at` is null."""

    _exclude_attrs: list[str] = ["id", "uuid", "owner"]

    @field_validator("name", mode="before")
    @classmethod
    def validate_branch_name(cls, value: str) -> str:
        checks = [
            (r".*/\.", "/."),
            (r"\.\.", ".."),
            (r"^/", "starts with /"),
            (r"//", "//"),
            (r"@{", "@{"),
            (r"\\", "backslash (\\)"),
            (r"[\000-\037\177 ~^:?*[]", "disallowed ASCII characters/patterns"),
            (r"\.lock$", "ends with .lock"),
            (r"/$", "ends with /"),
            (r"\.$", "ends with ."),
        ]

        offending_patterns = []

        for pattern, description in checks:
            if re.search(pattern, value):
                offending_patterns.append(description)

        if value == GLOBAL_BRANCH_NAME:
            return value  # this is the only allowed exception

        if offending_patterns:
            error_text = ", ".join(offending_patterns)
            raise ValidationError(f"Branch name contains invalid patterns or characters: {error_text}")

        return value

    @field_validator("branched_from", mode="before")
    @classmethod
    def set_branched_from(cls, value: str) -> str:
        return Timestamp(value).to_string()

    @field_validator("merge_started_at", mode="before")
    @classmethod
    def set_merge_started_at(cls, value: Timestamp | str | None) -> str | None:
        if value is None:
            return None
        return Timestamp(value).to_string()

    @field_validator("rebase_started_at", mode="before")
    @classmethod
    def set_rebase_started_at(cls, value: Timestamp | str | None) -> str | None:
        if value is None:
            return None
        return Timestamp(value).to_string()

    def get_branched_from(self) -> str:
        if not self.branched_from:
            raise RuntimeError(f"branched_from not set for branch {self.name}")
        return self.branched_from

    def get_created_at(self) -> str:
        if not self.created_at:
            raise RuntimeError(f"created_at not set for branch {self.name}")
        return self.created_at

    @property
    def is_terminal(self) -> bool:
        return self.status in TERMINAL_BRANCH_STATUSES

    @property
    def active_schema_hash(self) -> SchemaBranchHash:
        if self.schema_hash:
            return self.schema_hash

        raise InitializationError("The schema_hash has not been loaded for this branch")

    @property
    def schema_differs_from_default_branch(self) -> bool:
        if not self.schema_hash:
            return False

        origin_branch = self.get_origin_branch()
        if not origin_branch or not origin_branch.schema_hash:
            return False

        if self.schema_hash.main != origin_branch.schema_hash.main:
            return True

        return False

    @property
    def has_schema_changes(self) -> bool:
        return self.schema_differs_from_default_branch

    def update_schema_hash(self, at: Timestamp | str | None = None) -> bool:
        latest_schema = registry.schema.get_schema_branch(name=self.name)
        new_hash = latest_schema.get_hash_full()
        if self.schema_hash and new_hash.main == self.schema_hash.main:
            return False

        self.schema_changed_at = Timestamp(at).to_string()
        self.schema_hash = new_hash
        return True

    @classmethod
    async def get_by_name(cls, name: str, db: InfrahubDatabase, ignore_deleting: bool = True) -> Branch:
        query = """
        MATCH (n:Branch)
        WHERE n.name = $name
        AND NOT n.status IN $ignore_statuses
        RETURN n
        """

        params: dict[str, Any] = {"name": name}
        params["ignore_statuses"] = []
        if ignore_deleting:
            params["ignore_statuses"].append(BranchStatus.DELETING.value)

        results = await db.execute_query(query=query, params=params, name="branch_get_by_name", type=QueryType.READ)

        if len(results) == 0:
            raise BranchNotFoundError(identifier=name)

        return cls.from_db(results[0].values()[0])

    @classmethod
    async def get_list(
        cls,
        db: InfrahubDatabase,
        limit: int | None = 1000,
        offset: int | None = None,
        ids: list[str] | None = None,
        name: str | None = None,
        node_ordering: StandardNodeOrdering | None = None,
        branch_filters: BranchListFilters | None = None,
        exclude_global: bool = False,
        exclude_default: bool = False,
        exclude_terminal: bool = False,
        **kwargs: Any,  # noqa: ARG003
    ) -> list[Self]:
        """Return the branches matching the filters.

        Args:
            db: Database connection instance.
            limit: Page size, or None to read every match.
            offset: Number of matches to skip.
            ids: Restrict to these branch UUIDs, when `branch_filters` carries none.
            name: Restrict to this branch name, when `branch_filters` carries none.
            node_ordering: Ordering to apply; defaults to ascending database id.
            branch_filters: The full set of branch list filters.
            exclude_global: Drop the global branch from the result.
            exclude_default: Drop the default branch from the result.
            exclude_terminal: Drop MERGED and DELETING branches rather than only DELETING.

        Returns:
            The matching branches.

        """
        if branch_filters is None:
            branch_filters = BranchListFilters(name=name, ids=ids)
        else:
            branch_filters.ids = branch_filters.ids or ids
            branch_filters.name = branch_filters.name or name

        node_ordering = node_ordering or StandardNodeOrdering()
        query: Query = await BranchNodeGetListQuery.init(
            db=db,
            node_class=cls,
            branch_filters=branch_filters,
            exclude_global=exclude_global,
            exclude_default=exclude_default,
            exclude_terminal=exclude_terminal,
            limit=limit,
            offset=offset,
            node_ordering=node_ordering,
        )
        await query.execute(db=db)

        return [cls.from_db(node=result.get_node("n")) for result in query.get_results()]

    @classmethod
    async def get_list_count(
        cls,
        db: InfrahubDatabase,
        limit: int = 1000,
        ids: list[str] | None = None,
        name: str | None = None,
        partial_match: bool = False,
        branch_filters: BranchListFilters | None = None,
        node_ordering: StandardNodeOrdering | None = None,
        exclude_global: bool = False,
        exclude_default: bool = False,
        exclude_terminal: bool = False,
        **_kwargs: Any,
    ) -> int:
        if branch_filters is None:
            branch_filters = BranchListFilters(name=name, ids=ids, partial_match=partial_match)
        else:
            branch_filters.ids = branch_filters.ids or ids
            branch_filters.name = branch_filters.name or name
            branch_filters.partial_match = branch_filters.partial_match or partial_match

        node_ordering = node_ordering or StandardNodeOrdering()
        query: Query = await BranchNodeGetListQuery.init(
            db=db,
            node_class=cls,
            branch_filters=branch_filters,
            limit=limit,
            exclude_global=exclude_global,
            exclude_default=exclude_default,
            exclude_terminal=exclude_terminal,
            node_ordering=node_ordering,
        )
        return await query.count(db=db)

    @classmethod
    def isinstance(cls, obj: Any) -> bool:
        return isinstance(obj, cls)

    def get_origin_branch(self) -> Branch | None:
        """Return the branch Object of the origin_branch."""
        if not self.origin_branch or self.origin_branch == self.name:
            return None

        return registry.get_branch_from_registry(branch=self.origin_branch)

    def get_branches_in_scope(self) -> list[str]:
        """Return the list of all the branches that are constituing this branch.

        For now, either a branch is the default branch or it must inherit from it so we can only have 2 values at best
        But the idea is that it will change at some point in a future version.
        """
        default_branch = registry.default_branch
        if self.name == default_branch:
            return [self.name]

        return [default_branch, self.name]

    def get_branches_and_times_to_query(self, at: Timestamp | None = None) -> dict[frozenset, str]:
        """Return all the names of the branches that are constituing this branch with the associated times excluding the global branch."""
        at = Timestamp(at)

        if self.is_default:
            return {frozenset([self.name]): at.to_string()}

        time_default_branch = at

        # If the branch is isolated, and if the time requested is after the creation of the branch
        if self.is_isolated and at > Timestamp(self.branched_from):
            time_default_branch = Timestamp(self.branched_from)

        return {
            frozenset([self.origin_branch]): time_default_branch.to_string(),
            frozenset([self.name]): at.to_string(),
        }

    def get_branches_and_times_to_query_global(
        self,
        at: Timestamp | None = None,
        is_isolated: bool = True,
    ) -> dict[frozenset, str]:
        """Return all the names of the branches that are constituting this branch with the associated times."""
        at = Timestamp(at)

        if self.is_default:
            return {frozenset((GLOBAL_BRANCH_NAME, self.name)): at.to_string()}

        time_default_branch = at

        # If the branch is isolated, and if the time requested is after the creation of the branch
        if self.is_isolated and is_isolated and at > Timestamp(self.branched_from):
            time_default_branch = Timestamp(self.branched_from)

        return {
            frozenset((GLOBAL_BRANCH_NAME, self.origin_branch)): time_default_branch.to_string(),
            frozenset((GLOBAL_BRANCH_NAME, self.name)): at.to_string(),
        }

    def get_branches_and_times_for_range(
        self, start_time: Timestamp, end_time: Timestamp
    ) -> tuple[dict[str, str], dict[str, str]]:
        """Return the names of the branches that are constituing this branch with the start and end times."""
        start = {}
        end = {}

        time_branched_from = Timestamp(self.branched_from)
        time_created_at = Timestamp(self.created_at)

        # Ensure start time is not older than the creation of the branch (time_created_at)
        time_query_start = start_time
        if start_time < time_created_at:
            time_query_start = time_created_at

        start[self.name] = time_query_start.to_string()

        # START
        if not self.is_default and time_query_start <= time_branched_from:
            start[self.origin_branch] = time_branched_from.to_string()
        elif not self.is_default and time_query_start > time_branched_from:
            start[self.origin_branch] = time_query_start.to_string()

        # END
        end[self.name] = end_time.to_string()
        if not self.is_default:
            end[self.origin_branch] = end_time.to_string()

        return start, end

    async def create(self, db: InfrahubDatabase, user_id: str = SYSTEM_USER_ID) -> bool:
        self.graph_version = GRAPH_VERSION
        return await super().create(db=db, user_id=user_id)

    async def update(self, db: InfrahubDatabase, user_id: str = SYSTEM_USER_ID) -> bool:
        """Save every property of the branch, except those that a rebase of the branch owns.

        The start time of a rebase and the status from before that rebase are never written, and the status is not
        written while the database holds a start time for the branch, because this object can have been read before
        the rebase started. After the save, the object holds the values that the database holds for these three
        properties.

        Raises:
            Error: When the database holds no branch with the ID of this object.

        """
        self.updated_by = user_id
        self.updated_at = current_timestamp()
        properties = self.to_db()
        query = BranchUpdateQuery(branch_uuid=properties["uuid"], properties=properties)
        await query.execute(db=db)
        result = query.get_result()
        if not result:
            raise Error(f"Unexpected error, unable to update the node {self.id} / {self.uuid}.")
        stored = self.from_db(result.get_node("n"))
        self.status = stored.status
        self.rebase_started_at = stored.rebase_started_at
        self.status_before_rebase = stored.status_before_rebase
        return True

    async def delete(self, db: InfrahubDatabase) -> None:
        """Not supported on a Branch.

        The inherited implementation would drop the Branch vertex and silently leave every edge and
        vertex belonging to the branch behind, so it is refused rather than overridden.

        Raises:
            NotImplementedError: Always.

        """
        raise NotImplementedError("Unable to delete a Branch directly, use BranchDataDeleter instead.")

    def get_query_filter_relationships(
        self, rel_labels: list, at: Timestamp | None = None, include_outside_parentheses: bool = False
    ) -> tuple[list, dict]:
        """Generate a CYPHER Query filter from a list of relationships to query a part of the graph at a specific time and on a specific branch.

        Raises:
            TypeError: When `rel_labels` is not a list.

        """
        filters = []
        params: dict[str, Any] = {}

        if not isinstance(rel_labels, list):
            raise TypeError(f"rel_labels must be a list, not a {type(rel_labels)}")

        at = Timestamp(at)
        branches_times = self.get_branches_and_times_to_query_global(at=at)

        for idx, (branch_name, time_to_query) in enumerate(branches_times.items()):
            params[f"branch{idx}"] = list(branch_name)
            params[f"time{idx}"] = time_to_query

        for rel in rel_labels:
            filters_per_rel: list[str] = []
            for idx in range(len(branches_times)):
                filters_per_rel.extend(
                    (
                        f"({rel}.branch IN $branch{idx} AND {rel}.from <= $time{idx} AND {rel}.to IS NULL)",
                        f"({rel}.branch IN $branch{idx} AND {rel}.from <= $time{idx} AND {rel}.to > $time{idx})",
                    )
                )

            if not include_outside_parentheses:
                filters.append("\n OR ".join(filters_per_rel))

            filters.append("(" + "\n OR ".join(filters_per_rel) + ")")

        return filters, params

    def get_query_filter_path(
        self,
        at: Timestamp | str | None = None,
        is_isolated: bool = True,
        branch_agnostic: bool = False,
        variable_name: str = "r",
        params_prefix: str = "",
    ) -> tuple[str, dict]:
        """Generate a CYPHER Query filter based on a path to query a part of the graph at a specific time and on a specific branch.

        Examples:
            >>> rels_filter, rels_params = self.branch.get_query_filter_path(at=self.at)
            >>> self.params.update(rels_params)
            >>> query += "\n WHERE all(r IN relationships(p) WHERE %s)" % rels_filter

            There is a currently an assumption that the relationship in the path will be named 'r'

        """
        pp = params_prefix
        params: dict[str, Any] = {}
        at = Timestamp(at)
        at_str = at.to_string()
        if branch_agnostic:
            filter_str = (
                f"{variable_name}.from < ${pp}time1 AND ({variable_name}.to IS NULL or {variable_name}.to > ${pp}time1)"
            )
            params[f"{pp}time1"] = at_str
            return filter_str, params

        branches_times = self.get_branches_and_times_to_query_global(at=at, is_isolated=is_isolated)

        for idx, (branch_name, time_to_query) in enumerate(branches_times.items()):
            params[f"{pp}branch{idx}"] = list(branch_name)
            params[f"{pp}time{idx}"] = time_to_query

        filters: list[str] = []
        for idx in range(len(branches_times)):
            filters.extend(
                (
                    f"({variable_name}.branch IN ${pp}branch{idx} "
                    f"AND {variable_name}.from <= ${pp}time{idx} AND {variable_name}.to IS NULL)",
                    f"({variable_name}.branch IN ${pp}branch{idx} "
                    f"AND {variable_name}.from <= ${pp}time{idx} "
                    f"AND {variable_name}.to > ${pp}time{idx})",
                )
            )

        filter_str = "(" + "\n OR ".join(filters) + ")"

        return filter_str, params

    async def rebase(
        self, db: InfrahubDatabase, at: str | Timestamp | None = None, user_id: str = SYSTEM_USER_ID
    ) -> None:
        """Rebase the current Branch with its origin branch.

        Mutates this instance (`branched_from`, `status`) and persists it with the given `db`.
        """
        at = Timestamp(at)

        await self.rebase_graph(db=db, at=at)

        self.branched_from = at.to_string()
        self.status = BranchStatus.OPEN
        await self.save(db=db, user_id=user_id)

    async def rebase_graph(self, db: InfrahubDatabase, at: Timestamp) -> None:
        """Rebase all relationships on this branch to a new point in time.

        This method updates the graph to reflect the state of the branch as if it had been created
        at the specified timestamp. Relationships are processed as follows:

        - Relationships with no `to` timestamp and `from` <= at: Updated to start from `at`
        - Relationships with `to` < at: Deleted (ended before rebase point)
        - Relationships with `to` >= at: Updated to start from `at`

        Orphaned nodes (nodes with no remaining relationships) are also cleaned up.
        """
        query = await RebaseBranchQuery.init(db=db, branch=self, at=at)
        await query.execute(db=db)


registry.branch_object = Branch
