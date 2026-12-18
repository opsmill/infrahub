import importlib.metadata

__version__ = importlib.metadata.version("infrahub-server")

# Prefect runs its plugins on its first import, and Infrahub's plugin loads the configuration, which no module may be importing at that moment.
import prefect  # noqa: F401
