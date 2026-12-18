from prefect.settings import get_current_settings


def prefect_api_page_limit() -> int:
    """Return the largest number of records the Prefect API returns for one read, as Prefect's settings give it in this process."""
    return get_current_settings().server.api.default_limit
