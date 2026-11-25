"""Share the command's wall-clock deadline across forecast and timetable searches."""
from contextlib import contextmanager
from contextvars import ContextVar
from time import monotonic

_work = ContextVar('masar_deterministic_work', default=None)
_deadline = ContextVar('masar_deadline', default=None)


@contextmanager
def run_budget(seconds, deterministic_work=None):
    token = _deadline.set(monotonic() + seconds if seconds is not None else None)
    work_token = _work.set(deterministic_work)
    try:
        yield
    finally:
        _deadline.reset(token)
        _work.reset(work_token)


def remaining(seconds):
    deadline = _deadline.get()
    if deadline is None:
        return seconds
    available = deadline - monotonic()
    if available <= 0:
        raise TimeoutError('Run time budget exhausted.')
    return min(seconds, available)


def configure_search(solver):
    work = _work.get()
    if work is not None:
        solver.parameters.num_search_workers = 1
        solver.parameters.random_seed = 0
        solver.parameters.max_deterministic_time = work
        solver.parameters.max_time_in_seconds = float('inf')
    solver.parameters.max_time_in_seconds = remaining(solver.parameters.max_time_in_seconds)


def phase_time(seconds):
    """A deterministic search uses the same per-phase work limit on every machine."""
    return 2.0 if _work.get() is not None else seconds
