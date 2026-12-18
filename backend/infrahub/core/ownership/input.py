from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, Protocol

from infrahub.core.constants import TEMPLATE_COPIED_RELATIONSHIP_KINDS, InfrahubKind
from infrahub.core.schema import GenericSchema
from infrahub.exceptions import SchemaNotFoundError, ValidationError

from .models import (
    NODE_HOLDER,
    NODE_SOURCES_HOLDER,
    NODE_TARGET_HOLDER,
    NODE_TARGET_SOURCES_HOLDER,
    HolderKey,
    HolderList,
    HolderVertex,
    StoredNodeOwnership,
    StoredOwnerState,
)

if TYPE_CHECKING:
    from infrahub.core.schema import MainSchemaTypes
    from infrahub.core.schema.schema_branch import SchemaBranch

OWNERS_KEY = "owners"
OWNERS_PATH = f"node_metadata.{OWNERS_KEY}"
TARGET_OWNERS_KEY = "target_owners"
TARGET_OWNERS_PATH = f"node_metadata.{TARGET_OWNERS_KEY}"
TARGET_FIELD_OWNERS_KEY = "target_field_owners"
SOURCES_KEY = "sources"
SOURCES_PATH = f"node_metadata.{SOURCES_KEY}"
TARGET_SOURCES_KEY = "target_sources"
TARGET_SOURCES_PATH = f"node_metadata.{TARGET_SOURCES_KEY}"
TARGET_FIELD_SOURCES_KEY = "target_field_sources"
TARGET_FIELD_SOURCES_PATH = f"node_metadata.{TARGET_FIELD_SOURCES_KEY}"
RELATIONSHIP_LISTS_KEY = "relationship_lists"
"""The key of `node_metadata` that holds the `owners` and the `sources` of each relationship input, by name.

The GraphQL input has no such key: the mutation moves the lists of the relationship inputs there.
"""
OWNER_KINDS = frozenset({InfrahubKind.GENERICACCOUNT, InfrahubKind.ACCOUNTGROUP})
SOURCE_KINDS = OWNER_KINDS | {
    InfrahubKind.GENERICREPOSITORY,
    InfrahubKind.RESOURCEPOOL,
    InfrahubKind.PROFILE,
    InfrahubKind.OBJECTTEMPLATE,
}


@dataclass(frozen=True)
class ReferenceRule:
    """The kinds of node that an input can refer to, and the words that the errors use."""

    kinds: frozenset[str]
    name: str
    a_name: str
    allowed: str
    where: str = ""
    """Where the lookup reads the nodes, for the error of a node that it does not find."""

    @property
    def refusal(self) -> str:
        return f"Only {self.allowed} can be {self.a_name}"

    def on_default_branch(self) -> ReferenceRule:
        """Return the rule for the check on the default branch of a holder that writes on the global branch."""
        return replace(self, where=" on the default branch")


OWNER_RULE = ReferenceRule(kinds=OWNER_KINDS, name="owner", a_name="an owner", allowed="an account or an account group")
# Every node vertex has the label Node, so this rule refuses only a node that is not active.
SOURCE_RULE = ReferenceRule(kinds=frozenset({"Node"}), name="source", a_name="a source", allowed="a node")
PROFILE_SOURCE_RULE = replace(SOURCE_RULE, name="profile")
NODE_SOURCE_RULE = ReferenceRule(
    kinds=SOURCE_KINDS,
    name="source",
    a_name="a source",
    allowed="an account, an account group, a repository, a resource pool, a profile or an object template",
)
# A node reads an attribute with a profile in its sources as set by a profile, so a given profile would reset the value.
GIVEN_SOURCE_RULE = replace(
    NODE_SOURCE_RULE,
    kinds=SOURCE_KINDS - {InfrahubKind.PROFILE},
    allowed="an account, an account group, a repository, a resource pool or an object template",
)


class OwnerLookup(Protocol):
    async def read_labels(self, node_ids: list[str]) -> dict[str, set[str]]:
        """Return the labels of each node that is active."""
        ...

    async def find_ids_by_hfids(self, kind: str, hfids: list[tuple[str, ...]]) -> dict[tuple[str, ...], list[str]]:
        """Return the IDs of the active nodes of a kind that have each of these human-friendly IDs."""
        ...

    async def read(self, node_ids: list[str], attributes: bool = False) -> dict[str, StoredNodeOwnership]:
        """Return the stored owner states of each active node, with those of its attributes when asked."""
        ...


@dataclass(frozen=True)
class HfidReference:
    """A node that an input gives by its kind and its human-friendly ID."""

    kind: str
    hfid: tuple[str, ...]


@dataclass
class GivenOwners:
    """The owner list that an input gives to one holder, before the lookups in the database.

    Each reference is an ID or a kind with an HFID.
    """

    path: str
    rule: ReferenceRule
    references: list[str | HfidReference]
    global_write: bool = False
    """True when the holder, or a list that nodes take from it, writes on the global branch.

    The default branch must then also hold the nodes.
    """
    stored_ids: frozenset[str] = frozenset()
    """The IDs that the holder already stores. They are not checked again, so a node deleted later stops no update."""

    def ids_to_check(self, owner_ids: list[str] | tuple[str, ...]) -> list[str]:
        return [owner_id for owner_id in owner_ids if owner_id not in self.stored_ids]


async def check_owner_kinds(
    lookup: OwnerLookup, owner_ids: list[str], path: str, rule: ReferenceRule = OWNER_RULE
) -> None:
    """Refuse an owner that is not an active account or account group, or a node that the given rule refuses.

    Raises:
        ValidationError: When a node is not found, or is not of a kind of the rule.

    """
    await check_field_owner_kinds(lookup=lookup, owner_ids={path: owner_ids}, rule=rule)


async def check_field_owner_kinds(
    lookup: OwnerLookup, owner_ids: Mapping[str, list[str]], rule: ReferenceRule = OWNER_RULE
) -> None:
    """Refuse the nodes that several fields give with one read, and name the path of the field in the error.

    Args:
        lookup: The reader of the labels of the nodes.
        owner_ids: The IDs of the nodes that each path gives.
        rule: The kinds of node that the fields can refer to.

    Raises:
        ValidationError: When a node is not found, or is not of a kind of the rule.

    """
    labels = await _read_labels(lookup=lookup, owner_ids=[owner_id for ids in owner_ids.values() for owner_id in ids])
    for path, ids in owner_ids.items():
        _refuse_kinds(labels=labels, owner_ids=ids, path=path, rule=rule)


async def _read_labels(lookup: OwnerLookup, owner_ids: list[str]) -> dict[str, set[str]]:
    unique_ids = list(dict.fromkeys(owner_ids))
    return await lookup.read_labels(node_ids=unique_ids) if unique_ids else {}


def _refuse_kinds(labels: Mapping[str, set[str]], owner_ids: list[str], path: str, rule: ReferenceRule) -> None:
    for owner_id in owner_ids:
        if owner_id not in labels:
            raise ValidationError({path: f"{rule.name.capitalize()} not found{rule.where}: {owner_id}"})
        if not rule.kinds & labels[owner_id]:
            raise ValidationError({path: f"{rule.refusal}, not: {owner_id}"})


class OwnerInputParser:
    """Read the owners and the sources that a mutation gives, and refuse the whole input when one is not valid."""

    def __init__(self, schema_branch: SchemaBranch, lookup: OwnerLookup, default_branch_lookup: OwnerLookup) -> None:
        """Take a lookup on the branch of the request, and one on the default branch.

        A holder that writes on the global branch is visible on all branches, so the default branch must also hold
        its owners and its sources. The same lookup twice means that the request is on the default branch.
        """
        self.schema_branch = schema_branch
        self.lookup = lookup
        self.default_branch_lookup = default_branch_lookup

    async def parse(
        self,
        node_metadata: Mapping[str, Any],
        schema: MainSchemaTypes,
        data: Mapping[str, Any] | None = None,
        node_id: str | None = None,
    ) -> dict[HolderKey, StoredOwnerState]:
        """Return the owner state that the input gives to each holder. A key that is left out gives no state.

        A field entry that leaves out `owners` gives no state either. The sources of the input are the state of
        the holder of the sources.

        Args:
            node_metadata: The `node_metadata` input of the mutation, with the `owners` and the `sources` of the
                relationship inputs under their own key.
            schema: The schema of the node that the mutation writes.
            data: The input of the mutation, for the `owners` and the `sources` that it gives next to the value of an
                attribute.
            node_id: The node that an update writes. An ID that a holder of the node already stores is not checked.

        Raises:
            ValidationError: When an owner is not found, is not an account or an account group, has an unknown
                kind, has neither an ID nor a kind with an HFID, or has an HFID of the wrong length. The same
                checks apply to a source, with the kinds that can be a source. Also when the input gives owners or
                sources to the nodes of a kind that is not a profile or an object template, names a field that the
                kind does not have, or gives sources to a field that the profile or the template does not set. Also
                when an attribute or a relationship gives `sources: null`.

        """
        given: list[tuple[HolderKey, GivenOwners | None]] = []
        if OWNERS_KEY in node_metadata:
            given.append((NODE_HOLDER, self._given_owners(value=node_metadata[OWNERS_KEY], path=OWNERS_PATH)))
        if SOURCES_KEY in node_metadata:
            given.append(
                (
                    NODE_SOURCES_HOLDER,
                    self._given_owners(value=node_metadata[SOURCES_KEY], path=SOURCES_PATH, rule=NODE_SOURCE_RULE),
                )
            )
        gives = [
            key
            for key in (TARGET_OWNERS_KEY, TARGET_FIELD_OWNERS_KEY, TARGET_SOURCES_KEY, TARGET_FIELD_SOURCES_KEY)
            if key in node_metadata
        ]
        if gives and not (schema.is_profile_schema or schema.is_template_schema):
            lists = "sources" if gives[0] in {TARGET_SOURCES_KEY, TARGET_FIELD_SOURCES_KEY} else "owners"
            raise ValidationError(
                {
                    f"node_metadata.{gives[0]}": (
                        f"Only a profile or an object template gives {lists} to its nodes, not: {schema.kind}"
                    )
                }
            )
        if TARGET_OWNERS_KEY in node_metadata:
            given.append(
                (
                    NODE_TARGET_HOLDER,
                    self._given_owners(value=node_metadata[TARGET_OWNERS_KEY], path=TARGET_OWNERS_PATH),
                )
            )
        given.extend(self._given_target_sources(node_metadata=node_metadata, schema=schema))
        for name, value in (data or {}).items():
            if name not in schema.attribute_names or not isinstance(value, Mapping):
                continue
            if (entry := self._given_field(schema=schema, field=name, value=value, path=name)) is not None:
                given.append(entry)
            if SOURCES_KEY in value:
                given.append(
                    self._given_sources(
                        holder=HolderKey(vertex=HolderVertex.ATTRIBUTE, attribute=name),
                        value=value[SOURCES_KEY],
                        path=f"{name}.{SOURCES_KEY}",
                    )
                )
        for name, lists in (node_metadata.get(RELATIONSHIP_LISTS_KEY) or {}).items():
            holder = HolderKey.for_field(schema=schema, field_name=name)
            if holder is None:
                raise ValidationError({name: f"{name} is not a relationship of {schema.kind}"})
            if OWNERS_KEY in lists:
                given.append((holder, self._given_owners(value=lists[OWNERS_KEY], path=f"{name}.{OWNERS_KEY}")))
            if SOURCES_KEY in lists:
                given.append(self._given_sources(holder=holder, value=lists[SOURCES_KEY], path=f"{name}.{SOURCES_KEY}"))
        path = f"node_metadata.{TARGET_FIELD_OWNERS_KEY}"
        for item in node_metadata.get(TARGET_FIELD_OWNERS_KEY) or []:
            entry = self._given_field(
                # A profile or an object template gives owners to the fields of the kind that it is for.
                schema=self.schema_branch.get(name=schema.name, duplicate=False),
                field=item.get("field"),
                value=item,
                path=path,
                target=True,
            )
            if entry is None:
                continue
            if any(known == entry[0] for known, _ in given):
                raise ValidationError({path: f"The owners of {item['field']} are given two times"})
            given.append(entry)
        given = [
            (
                holder,
                replace(owners, global_write=True)
                if owners and self._writes_on_global_branch(holder=holder, schema=schema)
                else owners,
            )
            for holder, owners in given
        ]
        if node_id is not None and any(owners and owners.references for _, owners in given):
            stored = (
                await self.lookup.read(node_ids=[node_id], attributes=any(holder.is_attribute for holder, _ in given))
            ).get(node_id)
            if stored is not None:
                given = [
                    (
                        holder,
                        replace(owners, stored_ids=frozenset(stored.get(holder).owner_ids or ())) if owners else None,
                    )
                    for holder, owners in given
                ]
        resolved = iter(await self._resolve(given_lists=[owners for _, owners in given if owners is not None]))
        states: dict[HolderKey, StoredOwnerState] = {}
        for holder, owners in given:
            owner_ids = next(resolved) if owners is not None else None
            if holder.holds == HolderList.SOURCES:
                owner_ids = owner_ids or None
            states[holder] = StoredOwnerState(owner_ids=owner_ids)
        return states

    def _writes_on_global_branch(self, holder: HolderKey, schema: MainSchemaTypes) -> bool:
        """Tell if the holder, or the list that the nodes of a profile take from it, writes on the global branch."""
        if holder.is_branch_agnostic(schema=schema):
            return True
        if not (
            schema.is_profile_schema and holder.vertex == HolderVertex.TARGET_SET and holder.holds == HolderList.SOURCES
        ):
            return False
        # A profile also applies to nodes that the default branch holds, and each node writes the list on its field.
        target = self.schema_branch.get(name=schema.name, duplicate=False)
        kinds = (
            [self.schema_branch.get(name=kind, duplicate=False) for kind in target.used_by]
            if isinstance(target, GenericSchema)
            else [target]
        )
        receiving = holder.receiving()
        return any(
            (not receiving.is_attribute or receiving.attribute in kind.attribute_names)
            and receiving.is_branch_agnostic(schema=kind)
            for kind in kinds
        )

    def _given_field(
        self, schema: MainSchemaTypes, field: Any, value: Mapping[str, Any], path: str, target: bool = False
    ) -> tuple[HolderKey, GivenOwners | None] | None:
        holder = HolderKey.for_field(schema=schema, field_name=field, given=target) if isinstance(field, str) else None
        if holder is None:
            raise ValidationError({path: f"{field} is not an attribute or a relationship of {schema.kind}"})
        if OWNERS_KEY not in value:
            return None
        return holder, self._given_owners(value=value.get(OWNERS_KEY), path=f"{path}.{OWNERS_KEY}")

    def _given_target_sources(
        self, node_metadata: Mapping[str, Any], schema: MainSchemaTypes
    ) -> list[tuple[HolderKey, GivenOwners | None]]:
        """Return the sources that a profile or an object template gives to its nodes and to the fields of its nodes.

        Raises:
            ValidationError: When the profile or the template does not set a field, or gives it sources two times.

        """
        given: list[tuple[HolderKey, GivenOwners | None]] = []
        if TARGET_SOURCES_KEY in node_metadata:
            given.append(
                (
                    NODE_TARGET_SOURCES_HOLDER,
                    self._given_owners(
                        value=node_metadata[TARGET_SOURCES_KEY], path=TARGET_SOURCES_PATH, rule=GIVEN_SOURCE_RULE
                    ),
                )
            )
        for item in node_metadata.get(TARGET_FIELD_SOURCES_KEY) or []:
            holder = self._given_field_sources_holder(schema=schema, field=item.get("field"))
            if SOURCES_KEY not in item:
                continue
            if any(known == holder for known, _ in given):
                raise ValidationError(
                    {TARGET_FIELD_SOURCES_PATH: f"The sources of {item['field']} are given two times"}
                )
            path = f"{TARGET_FIELD_SOURCES_PATH}.{SOURCES_KEY}"
            given.append((holder, self._given_owners(value=item[SOURCES_KEY], path=path, rule=GIVEN_SOURCE_RULE)))
        return given

    def _given_field_sources_holder(self, schema: MainSchemaTypes, field: Any) -> HolderKey:
        """Return the holder of the sources that a profile or an object template gives to one field of its nodes.

        The given sources apply only with the value or the peers that the profile or the template sets, so the field
        must be one that its schema holds.

        Raises:
            ValidationError: When the profile or the template does not set the field.

        """
        target = self.schema_branch.get(name=schema.name, duplicate=False)
        holder = None
        if isinstance(field, str) and field in {*schema.attribute_names, *schema.relationship_names}:
            # The holder follows the relationship of the kind of the nodes, not the one of the profile or the template.
            holder = HolderKey.for_field(schema=target, field_name=field, given=True)
        if (
            holder is not None
            and schema.is_profile_schema
            and field in target.relationship_names
            and not target.get_relationship(name=field).support_profiles
        ):
            # The group relationships of a profile are its own, as a profile sets only those that support profiles.
            holder = None
        if (
            holder is not None
            and schema.is_template_schema
            and field in schema.relationship_names
            and schema.get_relationship(name=field).kind not in TEMPLATE_COPIED_RELATIONSHIP_KINDS
        ):
            # A template does not copy these peers to its nodes, so their sources would apply to nothing.
            holder = None
        if holder is None:
            raise ValidationError(
                {TARGET_FIELD_SOURCES_PATH: f"{field} is not an attribute or a relationship that {schema.kind} sets"}
            )
        return holder.sources()

    def _given_sources(self, holder: HolderKey, value: Any, path: str) -> tuple[HolderKey, GivenOwners | None]:
        # Null is refused, so that it stays free for an inherit state of the sources, if one comes later.
        if value is None:
            raise ValidationError({path: "Sources must be a list"})
        return holder.sources(), self._given_owners(value=value, path=path, rule=NODE_SOURCE_RULE)

    def _given_owners(self, value: Any, path: str, rule: ReferenceRule = OWNER_RULE) -> GivenOwners | None:
        if value is None:
            return None
        if not isinstance(value, list | tuple):
            raise ValidationError({path: f"{rule.name.capitalize()}s must be a list"})
        given = GivenOwners(path=path, rule=rule, references=[])
        for item in value:
            owner = item if isinstance(item, Mapping) else {}
            owner_id, kind, hfid = owner.get("id"), owner.get("kind"), owner.get("hfid")
            if isinstance(owner_id, str) and owner_id:
                given.references.append(owner_id)
            elif isinstance(kind, str) and kind and isinstance(hfid, list | tuple) and hfid:
                given.references.append(
                    self._hfid_reference(kind=kind, hfid=[str(part) for part in hfid], path=path, rule=rule)
                )
            else:
                raise ValidationError({path: f"Each {rule.name} must have an id, or a kind and an hfid"})
        return given

    def _hfid_reference(self, kind: str, hfid: list[str], path: str, rule: ReferenceRule) -> HfidReference:
        try:
            schema = self.schema_branch.get(name=kind, duplicate=False)
        except SchemaNotFoundError as exc:
            raise ValidationError({path: f"Unknown kind for {rule.a_name}: {kind}"}) from exc
        kinds = {schema.kind, *([] if isinstance(schema, GenericSchema) else schema.inherit_from)}
        if not kinds & rule.kinds:
            raise ValidationError({path: f"{rule.refusal}, not: {kind}"})
        hfid_length = len(schema.human_friendly_id or [])
        if hfid_length != len(hfid):
            raise ValidationError({path: f"The hfid of {kind} must have {hfid_length} value(s), not {len(hfid)}"})
        return HfidReference(kind=schema.kind, hfid=tuple(hfid))

    async def _resolve(self, given_lists: list[GivenOwners]) -> list[tuple[str, ...]]:
        """Return the owner IDs of each list, with one read of the given IDs and one HFID read for each kind.

        The IDs of the lists of the holders that write on the global branch are then read on the default branch.

        Raises:
            ValidationError: When a node is not found, or has a kind that the rule of its list refuses.

        """
        hfids_by_kind: dict[str, set[tuple[str, ...]]] = defaultdict(set)
        for given in given_lists:
            for reference in given.references:
                if isinstance(reference, HfidReference):
                    hfids_by_kind[reference.kind].add(reference.hfid)
        found: dict[str, dict[tuple[str, ...], list[str]]] = {}
        for kind, hfids in hfids_by_kind.items():
            found[kind] = await self.lookup.find_ids_by_hfids(kind=kind, hfids=sorted(hfids))
        labels = await _read_labels(
            lookup=self.lookup,
            owner_ids=[
                owner_id
                for given in given_lists
                for owner_id in given.ids_to_check([ref for ref in given.references if isinstance(ref, str)])
            ],
        )
        resolved: list[tuple[str, ...]] = []
        for given in given_lists:
            owner_ids: list[str] = []
            for reference in given.references:
                if isinstance(reference, str):
                    owner_ids.append(reference)
                    continue
                node_ids = found[reference.kind].get(reference.hfid, [])
                if len(node_ids) != 1:
                    message = f"{given.rule.name.capitalize()} not found: {reference.kind} {list(reference.hfid)}"
                    raise ValidationError({given.path: message})
                owner_ids.append(node_ids[0])
            _refuse_kinds(
                labels=labels,
                owner_ids=given.ids_to_check(
                    [reference for reference in given.references if isinstance(reference, str)]
                ),
                path=given.path,
                rule=given.rule,
            )
            resolved.append(tuple(dict.fromkeys(owner_ids)))
        await self._check_on_default_branch(
            global_lists=[
                (given, owner_ids) for given, owner_ids in zip(given_lists, resolved, strict=True) if given.global_write
            ]
        )
        return resolved

    async def _check_on_default_branch(self, global_lists: list[tuple[GivenOwners, tuple[str, ...]]]) -> None:
        if not global_lists or self.default_branch_lookup is self.lookup:
            return
        labels = await _read_labels(
            lookup=self.default_branch_lookup,
            owner_ids=[owner_id for given, ids in global_lists for owner_id in given.ids_to_check(ids)],
        )
        for given, owner_ids in global_lists:
            _refuse_kinds(
                labels=labels,
                owner_ids=given.ids_to_check(owner_ids),
                path=given.path,
                rule=given.rule.on_default_branch(),
            )
