import importlib.metadata
from functools import cache


@cache
def is_enterprise() -> bool:
    """Identify the installed edition even in processes that start without the Infrahub API."""
    try:
        importlib.metadata.version("infrahub-enterprise")
    except importlib.metadata.PackageNotFoundError:
        return False
    return True
