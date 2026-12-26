from __future__ import annotations

from graphene import ObjectType

from .mutations.account import (
    InfrahubAccountSelfUpdate,
    InfrahubAccountTokenCreate,
    InfrahubAccountTokenDelete,
)
from .mutations.branch import (
    BranchCreate,
    BranchDelete,
    BranchMerge,
    BranchRebase,
    BranchUpdate,
    BranchValidate,
)
from .mutations.check_definition import CheckDefinitionRequestRun
from .mutations.computed_attribute import RecomputeComputedAttribute, UpdateComputedAttribute
from .mutations.convert_object_type import ConvertObjectType
from .mutations.diff import DiffUpdateMutation
from .mutations.diff_conflict import ResolveDiffConflict
from .mutations.display_label import UpdateDisplayLabel
from .mutations.generator import GeneratorDefinitionRequestRun
from .mutations.hfid import UpdateHFID
from .mutations.preferences import InfrahubSetPreferences
from .mutations.profile import InfrahubProfilesRefresh
from .mutations.proposed_change import (
    ProposedChangeCheckForApprovalRevoke,
    ProposedChangeMerge,
    ProposedChangeRequestRunCheck,
    ProposedChangeReview,
)
from .mutations.relationship import RelationshipAdd, RelationshipRemove
from .mutations.repository import (
    ProcessRepository,
    ReadOnlyRepositoryCheckRefs,
    ReadOnlyRepositoryImportLastCommit,
    RepositoryDeliveryAbandon,
    RepositoryDeliveryRetry,
    ValidateRepositoryConnectivity,
)
from .mutations.resource_manager.ip_pools import IPAddressPoolGetResource, IPPrefixPoolGetResource
from .mutations.schema import SchemaDropdownAdd, SchemaDropdownRemove, SchemaEnumAdd, SchemaEnumRemove
from .mutations.schema_change import (
    SchemaChangeBeforeMergeResultCalculate,
    SchemaChangeStagedApply,
    SchemaChangeStagedDiscard,
    SchemaChangeStagedImpactCalculate,
)
from .mutations.task import InfrahubTaskCancel, InfrahubTaskRetry
from .queries import (
    AccountPermissions,
    AccountToken,
    BranchQueryList,
    InfrahubBranchQueryList,
    InfrahubEffectivePreferences,
    InfrahubGlobalPreferences,
    InfrahubGraphQLQueryReport,
    InfrahubInfo,
    InfrahubIPAddressGetNextAvailable,
    InfrahubIPPrefixGetNextAvailable,
    InfrahubNumberPoolAllocations,
    InfrahubNumberPoolDivisions,
    InfrahubNumberPoolUtilization,
    InfrahubPathTraversal,
    InfrahubReachableNodes,
    InfrahubRepositoryActivity,
    InfrahubRepositoryCommits,
    InfrahubResourcePoolAllocated,
    InfrahubResourcePoolUtilization,
    InfrahubSchemaChange,
    InfrahubSchemaChangeBeforeMergeResult,
    InfrahubSchemaChangeMergeApplication,
    InfrahubSchemaChangeRebaseApplication,
    InfrahubSearchAnywhere,
    InfrahubStatus,
    InfrahubUserPreferences,
    ProposedChangeAvailableActions,
    Relationship,
)
from .queries.convert_object_type_mapping import FieldsMappingTypeConversion
from .queries.diff.tree import DiffTreeQuery, DiffTreeSummaryQuery
from .queries.event import Event
from .queries.repository_branch_status.field import InfrahubRepositoryBranchStatus
from .queries.task import Task, TaskBranchStatus, TaskScheduledWorkflows

# Root query fields that require an authenticated session even when anonymous read access is
# enabled: they resolve data bound to the caller's identity. Enforced fail-closed at the edge by the
# permission-checker pipeline, on top of each resolver's own check.
QUERIES_REQUIRING_AUTHENTICATION = frozenset(
    {
        "InfrahubAccountToken",
        "InfrahubEffectivePreferences",
        "InfrahubUserPreferences",
        "InfrahubGlobalPreferences",
        "InfrahubSchemaChange",
        "InfrahubSchemaChangeBeforeMergeResult",
        "InfrahubSchemaChangeMergeApplication",
        "InfrahubSchemaChangeRebaseApplication",
    }
)


class InfrahubBaseQuery(ObjectType):
    Branch = BranchQueryList
    InfrahubAccountToken = AccountToken
    InfrahubPermissions = AccountPermissions

    DiffTree = DiffTreeQuery
    DiffTreeSummary = DiffTreeSummaryQuery

    Relationship = Relationship

    InfrahubBranch = InfrahubBranchQueryList
    InfrahubEffectivePreferences = InfrahubEffectivePreferences
    InfrahubUserPreferences = InfrahubUserPreferences
    InfrahubGlobalPreferences = InfrahubGlobalPreferences
    InfrahubGraphQLQueryReport = InfrahubGraphQLQueryReport
    InfrahubInfo = InfrahubInfo
    InfrahubStatus = InfrahubStatus

    InfrahubPathTraversal = InfrahubPathTraversal
    InfrahubReachableNodes = InfrahubReachableNodes
    InfrahubSearchAnywhere = InfrahubSearchAnywhere

    InfrahubRepositoryCommits = InfrahubRepositoryCommits
    InfrahubRepositoryActivity = InfrahubRepositoryActivity

    InfrahubSchemaChange = InfrahubSchemaChange
    InfrahubSchemaChangeMergeApplication = InfrahubSchemaChangeMergeApplication
    InfrahubSchemaChangeRebaseApplication = InfrahubSchemaChangeRebaseApplication
    InfrahubSchemaChangeBeforeMergeResult = InfrahubSchemaChangeBeforeMergeResult

    InfrahubTask = Task
    InfrahubEvent = Event
    InfrahubTaskBranchStatus = TaskBranchStatus
    InfrahubTaskScheduledWorkflows = TaskScheduledWorkflows
    InfrahubRepositoryBranchStatus = InfrahubRepositoryBranchStatus

    CoreProposedChangeAvailableActions = ProposedChangeAvailableActions

    InfrahubIPAddressGetNextAvailable = InfrahubIPAddressGetNextAvailable
    InfrahubIPPrefixGetNextAvailable = InfrahubIPPrefixGetNextAvailable
    InfrahubResourcePoolAllocated = InfrahubResourcePoolAllocated
    InfrahubResourcePoolUtilization = InfrahubResourcePoolUtilization
    InfrahubNumberPoolUtilization = InfrahubNumberPoolUtilization
    InfrahubNumberPoolDivisions = InfrahubNumberPoolDivisions
    InfrahubNumberPoolAllocations = InfrahubNumberPoolAllocations

    FieldsMappingTypeConversion = FieldsMappingTypeConversion


class InfrahubBaseMutation(ObjectType):
    InfrahubAccountTokenCreate = InfrahubAccountTokenCreate.Field()
    InfrahubAccountSelfUpdate = InfrahubAccountSelfUpdate.Field()
    InfrahubAccountTokenDelete = InfrahubAccountTokenDelete.Field()
    CoreProposedChangeRunCheck = ProposedChangeRequestRunCheck.Field()
    CoreProposedChangeMerge = ProposedChangeMerge.Field()
    CoreProposedChangeReview = ProposedChangeReview.Field()
    CoreGeneratorDefinitionRun = GeneratorDefinitionRequestRun.Field()
    CoreCheckDefinitionRun = CheckDefinitionRequestRun.Field()

    InfrahubIPPrefixPoolGetResource = IPPrefixPoolGetResource.Field()
    InfrahubIPAddressPoolGetResource = IPAddressPoolGetResource.Field()

    BranchCreate = BranchCreate.Field()
    BranchDelete = BranchDelete.Field()
    BranchRebase = BranchRebase.Field()
    BranchMerge = BranchMerge.Field()
    BranchUpdate = BranchUpdate.Field()
    BranchValidate = BranchValidate.Field()

    DiffUpdate = DiffUpdateMutation.Field()

    InfrahubTaskRetry = InfrahubTaskRetry.Field()
    InfrahubTaskCancel = InfrahubTaskCancel.Field()

    InfrahubReadOnlyRepositoryCheckRefs = ReadOnlyRepositoryCheckRefs.Field()
    InfrahubReadOnlyRepositoryImportLastCommit = ReadOnlyRepositoryImportLastCommit.Field()
    InfrahubRepositoryProcess = ProcessRepository.Field()
    InfrahubRepositoryDeliveryRetry = RepositoryDeliveryRetry.Field(
        description="Push every pending merge of a repository to its remote, in order, in a single push."
    )
    InfrahubRepositoryDeliveryAbandon = RepositoryDeliveryAbandon.Field(
        description=(
            "Abandon every pending merge of a repository. Nothing is removed from the remote, and no remote branch "
            "is deleted. Repository objects of the abandoned merges can stay on the default branch until the current "
            "commit is reimported."
        )
    )
    InfrahubRepositoryConnectivity = ValidateRepositoryConnectivity.Field()
    InfrahubUpdateComputedAttribute = UpdateComputedAttribute.Field()
    InfrahubUpdateDisplayLabel = UpdateDisplayLabel.Field()
    InfrahubUpdateHFID = UpdateHFID.Field()
    InfrahubRecomputeComputedAttribute = RecomputeComputedAttribute.Field()

    RelationshipAdd = RelationshipAdd.Field()
    RelationshipRemove = RelationshipRemove.Field()
    SchemaChangeBeforeMergeResultCalculate = SchemaChangeBeforeMergeResultCalculate.Field(
        description=(
            "Calculate and store the before-merge result for the branch of the request. Requires an authenticated "
            "account and a non-default branch. Changes neither branch."
        )
    )
    SchemaChangeStagedImpactCalculate = SchemaChangeStagedImpactCalculate.Field(
        description="Calculate again the impact of the staged schema change of the branch of the request. Returns the task of the calculation."
    )
    SchemaChangeStagedApply = SchemaChangeStagedApply.Field(
        description="Apply the staged schema change of the branch of the request. Returns the task of the apply."
    )
    SchemaChangeStagedDiscard = SchemaChangeStagedDiscard.Field(
        description="Delete the staged schema change of the branch of the request and its impact."
    )
    SchemaDropdownAdd = SchemaDropdownAdd.Field()
    SchemaDropdownRemove = SchemaDropdownRemove.Field()
    SchemaEnumAdd = SchemaEnumAdd.Field()
    SchemaEnumRemove = SchemaEnumRemove.Field()
    ResolveDiffConflict = ResolveDiffConflict.Field()

    ConvertObjectType = ConvertObjectType.Field()
    CoreProposedChangeCheckForApprovalRevoke = ProposedChangeCheckForApprovalRevoke.Field()
    InfrahubProfilesRefresh = InfrahubProfilesRefresh.Field()

    InfrahubSetPreferences = InfrahubSetPreferences.Field()
