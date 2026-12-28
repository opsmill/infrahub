from __future__ import annotations

import os
import socket
import time
from uuid import NAMESPACE_OID, uuid5

from testcontainers.core import container, docker_client, labels


def build_session_id() -> str:
    """Build an ID that differs between processes even when the random sources return the same bytes in each of them."""
    return str(uuid5(NAMESPACE_OID, f"{socket.gethostname()}:{os.getpid()}:{time.time_ns()}"))


def install_unique_session_id() -> None:
    """Replace the session ID that testcontainers puts in the name of its Ryuk container and in the container labels.

    Must run before the first container starts: Ryuk only removes the containers labelled with the ID it started with.
    """
    session_id = build_session_id()
    # testcontainers 4.x copies SESSION_ID into each module that imports it, so every copy needs the same value.
    for module in (labels, container, docker_client):
        module.SESSION_ID = session_id
