from __future__ import annotations

from typing import TYPE_CHECKING, Any

from graphene import Boolean, DateTime, Field, InputObjectType, Int, Interface, List, NonNull, ObjectType, String
from graphene.types.generic import GenericScalar

from infrahub import events

from .common import RelatedNode
from .enums import DiffAction

if TYPE_CHECKING:
    from graphql import GraphQLResolveInfo


class InfrahubMutatedAttribute(ObjectType):
    name = String(required=True)
    action = DiffAction(required=True)
    value = String(required=False)
    kind = String(required=True)
    value_previous = String(required=False)


class InfrahubMutatedRelationship(ObjectType):
    name = String(required=True)
    action = DiffAction(required=True)
    peer = Field(RelatedNode, required=True)


class EventNodeInterface(Interface):
    id = String(required=True, description="The ID of the event.")
    event = String(required=True, description="The name of the event.")
    branch = String(required=False, description="The branch where the event occurred.")
    account_id = String(required=False, description="The account ID that triggered the event.")
    occurred_at = DateTime(required=True, description="The timestamp when the event occurred.")
    level = Int(
        required=True,
        description="The level of the event 0 is a root level event, the child events will have 1 and grand children 2.",
    )
    primary_node = Field(
        RelatedNode, required=False, description="The primary Infrahub node this event is associated with."
    )
    related_nodes = List(
        NonNull(RelatedNode), required=True, description="Related Infrahub nodes this event is associated with."
    )
    has_children = Boolean(
        required=True, description="Indicates if the event is expected to have child events under it"
    )
    parent_id = String(required=False, description="The event ID of the direct parent to this event.")

    @classmethod
    def resolve_type(
        cls,
        instance: dict[str, Any],
        info: GraphQLResolveInfo,  # noqa: ARG003
    ) -> type[ObjectType]:
        if "event" in instance:
            return EVENT_TYPES.get(instance["event"], StandardEvent)
        return StandardEvent


class EventNodes(ObjectType):
    node = Field(EventNodeInterface)


class BranchEventTypeFilter(InputObjectType):
    branches = List(NonNull(String), required=True, description="Name of impacted branches")


class GroupAutoCreateEventTypeFilter(InputObjectType):
    idp = List(
        NonNull(String),
        required=False,
        description="Filter by the configured identity-provider name",
    )
    protocol = List(
        NonNull(String),
        required=False,
        description="Filter by authentication protocol",
    )


class EventTypeFilter(InputObjectType):
    branch_merged = Field(
        BranchEventTypeFilter, required=False, description="Filters specific to infrahub.branch.merged events"
    )
    branch_rebased = Field(
        BranchEventTypeFilter, required=False, description="Filters specific to infrahub.branch.rebased events"
    )
    group_auto_create = Field(
        GroupAutoCreateEventTypeFilter,
        required=False,
        description='Filters specific to "infrahub.group.auto_create[...]" events',
    )


# ---------------------------------------
# Branch events
# ---------------------------------------
class BranchCreatedEvent(ObjectType):
    class Meta:
        interfaces = (EventNodeInterface,)

    created_branch = String(required=True, description="The name of the branch that was created")
    payload = Field(GenericScalar, required=True)


class BranchMergedEvent(ObjectType):
    class Meta:
        interfaces = (EventNodeInterface,)

    source_branch = String(required=True, description="The name of the branch that was merged into the default branch")


class BranchRebasedEvent(ObjectType):
    class Meta:
        interfaces = (EventNodeInterface,)

    rebased_branch = String(
        required=True, description="The name of the branch that was rebased and aligned with the default branch"
    )
    payload = Field(GenericScalar, required=True)


class BranchDeletedEvent(ObjectType):
    class Meta:
        interfaces = (EventNodeInterface,)

    deleted_branch = String(required=True, description="The name of the branch that was deleted")
    proposed_change_id = String(required=False, description="Proposed change ID if available")
    payload = Field(GenericScalar, required=True)


# ---------------------------------------
# Proposed change events
# ---------------------------------------
class ProposedChangeReviewEvent(ObjectType):
    class Meta:
        interfaces = (EventNodeInterface,)

    reviewer_account_id = String(required=True, description="The ID of the user who reviewed the proposed change")
    reviewer_account_name = String(required=True, description="The name of the user who reviewed the proposed change")
    reviewer_decision = String(required=True, description="The decision made by the reviewer")
    payload = Field(GenericScalar, required=True)


class ProposedChangeReviewRevokedEvent(ObjectType):
    class Meta:
        interfaces = (EventNodeInterface,)

    reviewer_account_id = String(required=True, description="The ID of the user who reviewed the proposed change")
    reviewer_account_name = String(required=True, description="The name of the user who reviewed the proposed change")
    reviewer_former_decision = String(required=True, description="The decision made by the reviewer")
    payload = Field(GenericScalar, required=True)


class ProposedChangeApprovalsRevokedEvent(ObjectType):
    class Meta:
        interfaces = (EventNodeInterface,)

    payload = Field(GenericScalar, required=True)


class ProposedChangeReviewRequestedEvent(ObjectType):
    class Meta:
        interfaces = (EventNodeInterface,)

    requested_by_account_id = String(
        required=True, description="The ID of the user who requested the proposed change to be reviewed"
    )
    requested_by_account_name = String(
        required=True, description="The name of the user who requested the proposed change to be reviewed"
    )
    payload = Field(GenericScalar, required=True)


class ProposedChangeMergedEvent(ObjectType):
    class Meta:
        interfaces = (EventNodeInterface,)

    merged_by_account_id = String(required=True, description="The ID of the user who merged the proposed change")
    merged_by_account_name = String(required=True, description="The name of the user who merged the proposed change")
    payload = Field(GenericScalar, required=True)


class ProposedChangeThreadEvent(ObjectType):
    class Meta:
        interfaces = (EventNodeInterface,)

    payload = Field(GenericScalar, required=True)


# ---------------------------------------
# Account events
# ---------------------------------------
class AccountLoggedInEventType(ObjectType):
    class Meta:
        interfaces = (EventNodeInterface,)

    kind = String(required=True, description="The type of account object")
    account_name = String(required=True, description="Username of the account")
    account_type = String(required=True, description="USER or SCRIPT")
    auth_method = String(required=True, description="How they authenticated")
    session_id = String(required=True, description="UUID of the session")
    groups = List(NonNull(String), required=True, description="List of group names/IDs")
    roles = List(NonNull(String), required=True, description="List of role names/IDs")
    identity_source = String(required=False, description="External identity provider name (if applicable)")
    client_ip = String(required=False, description="Source IP address")
    user_agent = String(required=False, description="Browser/client info")
    timestamp = DateTime(required=True, description="When the login occurred (UTC)")
    payload = Field(GenericScalar, required=True)


class AccountLoggedOutEventType(ObjectType):
    class Meta:
        interfaces = (EventNodeInterface,)

    kind = String(required=True, description="The type of account object")
    account_name = String(required=True, description="Username of the account")
    session_id = String(required=True, description="UUID of the session being terminated")
    logout_type = String(required=True, description="How logout occurred")
    client_ip = String(required=False, description="Source IP address")
    user_agent = String(required=False, description="Browser/client info")
    timestamp = DateTime(required=True, description="When the logout occurred (UTC)")
    payload = Field(GenericScalar, required=True)


# ---------------------------------------
# Node/Object events
# ---------------------------------------
class NodeMutatedEvent(ObjectType):
    class Meta:
        interfaces = (EventNodeInterface,)

    payload = Field(GenericScalar, required=True)
    attributes = Field(List(of_type=NonNull(InfrahubMutatedAttribute), required=True), required=True)
    relationships = Field(List(of_type=NonNull(InfrahubMutatedRelationship), required=True), required=True)


class ArtifactEvent(ObjectType):
    class Meta:
        interfaces = (EventNodeInterface,)

    checksum = String(required=True, description="The current checksum of the artifact")
    checksum_previous = String(required=False, description="The previous checksum of the artifact")
    storage_id = String(required=True, description="The current storage_id of the artifact")
    storage_id_previous = String(required=False, description="The previous storage_id of the artifact")
    artifact_definition_id = String(required=True, description="Artifact definition ID")


class GroupEvent(ObjectType):
    class Meta:
        interfaces = (EventNodeInterface,)

    members = List(NonNull(RelatedNode), required=True, description="Group members modified in this event")
    ancestors = List(NonNull(RelatedNode), required=True, description="Ancestor groups of this impacted group")


# ---------------------------------------
# Group auto-create events
# ---------------------------------------
class GroupAutoCreatedEventType(ObjectType):
    class Meta:
        interfaces = (EventNodeInterface,)

    idp = String(required=True, description="Configured name of the originating identity provider")
    triggering_user_id = String(required=True, description="UUID of the account whose login produced the event")
    triggering_user_name = String(required=True, description="Login identifier of the triggering account")
    protocol = String(required=True, description="Authentication protocol used for the login")
    group_id = String(required=True, description="UUID of the newly created group")
    group_name = String(required=True, description="Local name of the new group")
    source_pattern = String(required=True, description="Raw regex pattern from the configured filter that matched")
    origin_value = String(required=True, description="Configured provider name written to the group's origin attribute")
    payload = Field(GenericScalar, required=True)


class GroupAutoCreateRejectedEventType(ObjectType):
    class Meta:
        interfaces = (EventNodeInterface,)

    idp = String(required=True, description="Configured name of the originating identity provider")
    triggering_user_id = String(required=True, description="UUID of the account whose login produced the event")
    triggering_user_name = String(required=True, description="Login identifier of the triggering account")
    protocol = String(required=True, description="Authentication protocol used for the login")
    rejected_claim_value = String(required=True, description="Verbatim, length-truncated rejected claim value")
    payload = Field(GenericScalar, required=True)


class GroupAutoCreateCappedEventType(ObjectType):
    class Meta:
        interfaces = (EventNodeInterface,)

    idp = String(required=True, description="Configured name of the originating identity provider")
    triggering_user_id = String(required=True, description="UUID of the account whose login produced the event")
    triggering_user_name = String(required=True, description="Login identifier of the triggering account")
    protocol = String(required=True, description="Authentication protocol used for the login")
    cap_value = Int(required=True, description="Configured per-login cap value")
    dropped_claims = List(
        NonNull(String), required=True, description="Verbatim, per-entry length-truncated dropped claims"
    )
    dropped_count = Int(required=True, description="Total count of dropped claims for this login")
    payload = Field(GenericScalar, required=True)


# ---------------------------------------
# Schema change events
# ---------------------------------------
class SchemaChangeEvent(ObjectType):
    """An event of a schema change: staged, discarded or applied. Holds no operation and no impact."""

    class Meta:
        interfaces = (EventNodeInterface,)

    schema_change_id = String(required=True, description="The ID of the schema change.")


class StandardEvent(ObjectType):
    class Meta:
        interfaces = (EventNodeInterface,)

    payload = Field(GenericScalar, required=True)


EVENT_TYPES: dict[str, type[ObjectType]] = {
    events.AccountLoggedInEvent.event_name: AccountLoggedInEventType,
    events.AccountLoggedOutEvent.event_name: AccountLoggedOutEventType,
    events.ArtifactCreatedEvent.event_name: ArtifactEvent,
    events.ArtifactUpdatedEvent.event_name: ArtifactEvent,
    events.NodeCreatedEvent.event_name: NodeMutatedEvent,
    events.NodeUpdatedEvent.event_name: NodeMutatedEvent,
    events.NodeDeletedEvent.event_name: NodeMutatedEvent,
    events.BranchCreatedEvent.event_name: BranchCreatedEvent,
    events.BranchMergedEvent.event_name: BranchMergedEvent,
    events.BranchRebasedEvent.event_name: BranchRebasedEvent,
    events.BranchDeletedEvent.event_name: BranchDeletedEvent,
    events.GroupMemberAddedEvent.event_name: GroupEvent,
    events.GroupMemberRemovedEvent.event_name: GroupEvent,
    events.GroupAutoCreatedEvent.event_name: GroupAutoCreatedEventType,
    events.GroupAutoCreateRejectedEvent.event_name: GroupAutoCreateRejectedEventType,
    events.GroupAutoCreateCappedEvent.event_name: GroupAutoCreateCappedEventType,
    events.ProposedChangeApprovedEvent.event_name: ProposedChangeReviewEvent,
    events.ProposedChangeApprovalRevokedEvent.event_name: ProposedChangeReviewRevokedEvent,
    events.ProposedChangeRejectedEvent.event_name: ProposedChangeReviewEvent,
    events.ProposedChangeRejectionRevokedEvent.event_name: ProposedChangeReviewRevokedEvent,
    events.ProposedChangeReviewRequestedEvent.event_name: ProposedChangeReviewRequestedEvent,
    events.ProposedChangeApprovalsRevokedEvent.event_name: ProposedChangeApprovalsRevokedEvent,
    events.ProposedChangeMergedEvent.event_name: ProposedChangeMergedEvent,
    events.ProposedChangeThreadCreatedEvent.event_name: ProposedChangeThreadEvent,
    events.ProposedChangeThreadUpdatedEvent.event_name: ProposedChangeThreadEvent,
    events.SchemaChangeStagedEvent.event_name: SchemaChangeEvent,
    events.SchemaChangeDiscardedEvent.event_name: SchemaChangeEvent,
    events.SchemaChangeAppliedEvent.event_name: SchemaChangeEvent,
    "undefined": StandardEvent,
}
