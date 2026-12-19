from neo4j.exceptions import ConnectionAcquisitionTimeoutError, Neo4jError, ServiceUnavailable, SessionExpired

from infrahub.exceptions import DatabaseError, QueryError, QueryTimeoutError

RECORD_WRITE_ERRORS = (DatabaseError, QueryError, QueryTimeoutError, Neo4jError, SessionExpired)
"""The errors that a schema change record write raises after its retries, which a best-effort write logs."""

MERGE_RECORD_ERRORS = (*RECORD_WRITE_ERRORS, ConnectionAcquisitionTimeoutError, ServiceUnavailable)
"""A merge can also lose a connection while reading counts or time out waiting for a count session."""


class BeforeMergeSourceMissingError(ValueError):
    """The branch or a schema change needed to store a pre-merge result is unavailable."""
