from fastapi import APIRouter
from fastapi.param_functions import Depends
from prefect.server.database import PrefectDBInterface, aprovide_database_interface
from prefect.settings import get_current_settings
from sqlalchemy import text

from .database import query_events
from .models import InfrahubEventfilterInput, InfrahubEventPage, default_range

router = APIRouter(prefix="/events", tags=["Infrahub"])


@router.post(
    "/filter",
)
async def read_infrahub_events(
    event_filter: InfrahubEventfilterInput,
    db: PrefectDBInterface = Depends(aprovide_database_interface),  # noqa: B008
) -> InfrahubEventPage:
    event_filter.filter.set_prefix()

    async with db.session_context() as session:
        if session.bind is not None and session.bind.dialect.name == "postgresql":
            # Postgres may switch a prepared statement to a generic plan after five executions,
            # and for these event filters that plan is a quadratic join that stalls for tens of seconds.
            await session.execute(text("SET LOCAL plan_cache_mode = force_custom_plan"))
        events, total = await query_events(
            session=session,
            filter=event_filter.filter,
            retention=default_range(event_retention=get_current_settings().server.events.retention_period),
            page_size=event_filter.limit,
            offset=event_filter.offset,
            include_total=event_filter.include_total,
        )

        return InfrahubEventPage(
            events=events,
            total=total,
        )
