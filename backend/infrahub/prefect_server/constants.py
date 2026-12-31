from datetime import timedelta

# Defined here because the stock Prefect image loads this package without the rest of Infrahub.
MINIMUM_RETENTION = timedelta(days=1)
MAXIMUM_RETENTION = timedelta(days=365)
