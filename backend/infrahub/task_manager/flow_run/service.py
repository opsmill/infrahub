from prefect.client.orchestration import PrefectClient

from infrahub.database import InfrahubDatabase
from infrahub.exceptions import ValidationError
from infrahub.services.adapters.cache import InfrahubCache
from infrahub.task_manager.limits import prefect_api_page_limit

from .cache_key import FlowRunCountCacheKeyBuilder
from .count import FlowRunCounter, FlowRunCounterProtocol
from .enrichment import RelatedNodeEnricher, RelatedNodeEnricherProtocol
from .filters import FlowRunFilterBuilder
from .models import (
    EnrichedFlowRun,
    FlowHttpCaptures,
    FlowLogs,
    FlowProgress,
    FlowRunFetchOptions,
    FlowRunQueryCriteria,
    FlowRunQueryResult,
    RelatedNodesInfo,
)
from .prefect_client import PrefectClientAdapter
from .reader import FlowRunReader, FlowRunReaderProtocol
from .tags import WorkflowTagDecoder


class PrefectTaskService:
    """Gather flow-run data from Prefect and the graph, returning transport-agnostic results."""

    def __init__(
        self,
        filter_builder: FlowRunFilterBuilder,
        reader: FlowRunReaderProtocol,
        counter: FlowRunCounterProtocol,
        enricher: RelatedNodeEnricherProtocol,
        tag_decoder: WorkflowTagDecoder,
        page_limit: int,
    ) -> None:
        """Build the service.

        Args:
            page_limit: The largest number of flow runs the Prefect API returns for one read.

        """
        self.filter_builder = filter_builder
        self.reader = reader
        self.counter = counter
        self.enricher = enricher
        self.tag_decoder = tag_decoder
        self.page_limit = page_limit

    async def query(self, criteria: FlowRunQueryCriteria, options: FlowRunFetchOptions) -> FlowRunQueryResult:
        """Count and read the flow runs that match the criteria, as the options select.

        Raises:
            ValidationError: When runs are read with a limit greater than the number of flow runs Prefect
                returns in one call.

        """
        # Only a read of the runs sends the limit to Prefect, so a count alone accepts any limit.
        if options.include_runs and criteria.limit is not None and criteria.limit > self.page_limit:
            raise ValidationError(input_value=f"limit cannot be greater than {self.page_limit}")

        result = FlowRunQueryResult()

        flow_filter = self.filter_builder.build_flow_filter(workflows=criteria.workflows)
        flow_run_filter = self.filter_builder.build_flow_run_filter(criteria=criteria)

        if options.include_count:
            result.count = await self.counter.count(flow_filter=flow_filter, flow_run_filter=flow_run_filter)

        if not options.include_runs:
            return result

        flows = await self.reader.read_flow_runs(
            flow_filter=flow_filter,
            flow_run_filter=flow_run_filter,
            limit=criteria.limit,
            offset=criteria.offset,
        )
        flow_ids = [flow.id for flow in flows]

        logs = FlowLogs()
        if options.include_logs:
            logs = await self.reader.read_logs(
                flow_ids=flow_ids, log_limit=options.log_limit, log_offset=options.log_offset
            )

        progress = FlowProgress()
        if options.include_progress:
            progress = await self.reader.read_progress(flow_ids=flow_ids)

        http_captures = FlowHttpCaptures()
        if options.include_http:
            http_captures = await self.reader.read_http(flow_ids=flow_ids)

        related_nodes = RelatedNodesInfo()
        if options.include_related_nodes:
            related_nodes = await self.enricher.enrich(flows=flows)

        workflow_names: dict = {}
        if options.include_workflow:
            unique_flow_ids = {flow.flow_id for flow in flows}
            workflow_names = {flow.id: flow.name for flow in await self.reader.read_flows(ids=list(unique_flow_ids))}

        result.runs = [
            EnrichedFlowRun(
                flow_run=flow,
                branch=self.tag_decoder.branch_name(flow),
                related_nodes=related_nodes.get_related_nodes(flow_id=flow.id),
                workflow_name=workflow_names.get(flow.flow_id),
                workflow_type=self.tag_decoder.workflow_type(flow),
                progress=progress.data.get(flow.id),
                logs=list(logs.logs.get(flow.id, [])),
                http=http_captures.data.get(flow.id),
            )
            for flow in flows
        ]

        return result


def build_prefect_task_service(db: InfrahubDatabase, client: PrefectClient, cache: InfrahubCache) -> PrefectTaskService:
    tag_decoder = WorkflowTagDecoder()
    prefect = PrefectClientAdapter(client)
    page_limit = prefect_api_page_limit()
    return PrefectTaskService(
        filter_builder=FlowRunFilterBuilder(),
        reader=FlowRunReader(client=prefect, page_limit=page_limit),
        counter=FlowRunCounter(client=prefect, cache=cache, cache_key_builder=FlowRunCountCacheKeyBuilder()),
        enricher=RelatedNodeEnricher(db=db, tag_decoder=tag_decoder),
        tag_decoder=tag_decoder,
        page_limit=page_limit,
    )
