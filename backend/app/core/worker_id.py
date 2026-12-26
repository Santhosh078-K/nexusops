import os
import socket
import threading
import uuid
from typing import Optional

_PROCESS_ID = f"{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex[:8]}"


def get_worker_instance_id() -> str:
    """Return a unique identifier for the current application worker process."""
    return _PROCESS_ID


def build_job_lock_owner(kind: str) -> str:
    """Build a lock owner string scoped to this worker process and thread."""
    return f"{_PROCESS_ID}:{kind}:{threading.get_ident()}"


def is_owned_by_worker(locked_by: Optional[str], worker_owner: Optional[str]) -> bool:
    """Return True if locked_by belongs to the specified worker process/owner."""
    if not locked_by or not worker_owner:
        return False
    return locked_by == worker_owner or locked_by.startswith(f"{worker_owner}:")
