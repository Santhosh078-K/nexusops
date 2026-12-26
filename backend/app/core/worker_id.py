import os
import socket
import threading
import uuid
from datetime import datetime, timezone
from typing import Optional

from app.core.database import SessionLocal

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


class LeaseHeartbeat:
    """Background daemon thread that periodically renews locked_at for an owned running job.

    Prevents healthy long-running jobs from being falsely recovered as stale while
    never stealing or renewing a lock owned by another worker or already cancelled.
    """

    def __init__(
        self,
        model_cls,
        record_id: int,
        worker_id: str,
        interval_seconds: float = 30.0,
        session_factory=SessionLocal,
    ) -> None:
        self._model_cls = model_cls
        self._record_id = record_id
        self._worker_id = worker_id
        self._interval = max(0.05, float(interval_seconds))
        self._session_factory = session_factory
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def renew_once(self) -> bool:
        """Attempt a single ownership-verified lease renewal. Returns True if renewed."""
        db = self._session_factory()
        try:
            now = datetime.now(timezone.utc)
            updated = (
                db.query(self._model_cls)
                .filter(
                    self._model_cls.id == self._record_id,
                    self._model_cls.locked_by == self._worker_id,
                    self._model_cls.status == "running",
                )
                .update({"locked_at": now}, synchronize_session=False)
            )
            db.commit()
            return updated == 1
        except Exception:
            db.rollback()
            return False
        finally:
            db.close()

    def _run(self) -> None:
        while not self._stop_event.wait(self._interval):
            if not self.renew_once():
                break

    def start(self) -> "LeaseHeartbeat":
        self._thread = threading.Thread(
            target=self._run,
            name=f"lease-hb-{self._model_cls.__tablename__}-{self._record_id}",
            daemon=True,
        )
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(timeout=2.0)

    def __enter__(self) -> "LeaseHeartbeat":
        return self.start()

    def __exit__(self, exc_type, exc, tb) -> None:
        self.stop()
