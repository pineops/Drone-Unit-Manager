"""Long work run on a thread, with its status kept for the page to poll.

A manual sync can run for minutes. Behind Cloudflare a request that has not
answered in 100 seconds is cut off, so the browser reported a failure while
the sync carried on. The start routes now hand the work to a job and answer at
once, and the page polls the job until it finishes. Jobs live in memory: the
app runs one process, and a job does not outlive the process running it.
"""

import logging
import threading
import uuid
from datetime import datetime, timezone
from typing import Callable

logger = logging.getLogger(__name__)

# Finished jobs kept for polling; the oldest go first.
MAX_KEPT = 20

_jobs: dict[str, dict] = {}
_jobs_lock = threading.Lock()

# Shown to pollers for a failure that is not a JobFailed; the detail is logged.
JOB_FAILED = "The job failed. Details are in the server log."


class JobFailed(Exception):
    """A failure whose message is fixed text, safe to show the person polling."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _prune() -> None:
    finished = [j for j in _jobs.values() if j["status"] != "running" and not j["kept"]]
    finished.sort(key=lambda j: j["finished_at"])
    for job in finished[:max(0, len(_jobs) - MAX_KEPT)]:
        del _jobs[job["id"]]


def start(kind: str, work: Callable[..., dict], on_finish: Callable[[], None] | None = None,
          with_progress: bool = False, kept: bool = False) -> str:
    """Run ``work`` on a thread and return the job id at once.

    ``work`` returns the result to report; an exception marks the job failed.
    ``on_finish`` runs afterwards either way (a caller releases a lock here).
    With ``with_progress``, ``work`` is called with a function that takes a
    dict and shows it as the job's ``progress`` to pollers. A ``kept`` job is
    never pruned until ``release`` lets it go.
    """
    job_id = uuid.uuid4().hex
    job = {"id": job_id, "kind": kind, "status": "running", "started_at": _now(),
           "finished_at": None, "result": None, "error": None, "progress": None, "kept": kept}

    def report(progress: dict) -> None:
        job["progress"] = dict(progress)
    with _jobs_lock:
        _prune()
        _jobs[job_id] = job

    def run():
        status = "failed"
        try:
            job["result"] = work(report) if with_progress else work()
            status = "done"
        except Exception as exc:
            logger.exception("Job %s (%s) failed", job_id, kind)
            job["error"] = str(exc) if isinstance(exc, JobFailed) else JOB_FAILED
        finally:
            # finished_at before status: a poller that sees the job finished
            # also sees when, and pruning never sorts a finished job without one.
            job["finished_at"] = _now()
            job["status"] = status
            if on_finish:
                on_finish()

    threading.Thread(target=run, name=f"job-{kind}", daemon=True).start()
    return job_id


def get(job_id: str) -> dict | None:
    """A copy of the job's current state, or None if unknown."""
    with _jobs_lock:
        job = _jobs.get(job_id)
        return dict(job) if job else None


def release(job_id: str) -> None:
    """Let a kept job be pruned like any other."""
    with _jobs_lock:
        job = _jobs.get(job_id)
        if job:
            job["kept"] = False
