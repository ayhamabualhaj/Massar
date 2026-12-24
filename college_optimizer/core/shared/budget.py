"""Share the command's wall-clock deadline across forecast and timetable searches."""

from contextlib import contextmanager
from contextvars import ContextVar
from time import monotonic

_work = ContextVar('massar_deterministic_work', default=None)
_deadline = ContextVar('massar_deadline', default=None)
_cores = ContextVar('massar_cores', default=None)


@contextmanager
def run_budget(seconds, deterministic_work=None, cores=None):
    token = _deadline.set(monotonic() + seconds if seconds is not None else None)
    work_token = _work.set(deterministic_work)
    cores_token = _cores.set(cores)
    try:
        yield
    finally:
        _deadline.reset(token)
        _work.reset(work_token)
        _cores.reset(cores_token)


def remaining(seconds: float) -> float:
    deadline = _deadline.get()
    if deadline is None:
        return seconds
    available = deadline - monotonic()
    if available <= 0:
        raise TimeoutError('Run time budget exhausted.')
    return min(seconds, available)


def repeatable_search(solver):
    """With --deterministic-work, make the search give the same answer on every run.

    One worker, a fixed seed and a limit in work units instead of seconds: the result then
    depends only on the input, not on the machine's speed or thread timing.
    """
    work = _work.get()
    if work is not None:
        solver.parameters.num_workers = 1
        solver.parameters.random_seed = 0
        solver.parameters.max_deterministic_time = work
        solver.parameters.max_time_in_seconds = float('inf')


def configure_search(solver):
    """Apply --deterministic-work and keep the search inside the command's time and core budgets."""
    if _cores.get() is not None:
        solver.parameters.num_workers = min(solver.parameters.num_workers or _cores.get(), _cores.get())
    repeatable_search(solver)
    solver.parameters.max_time_in_seconds = remaining(solver.parameters.max_time_in_seconds)


def phase_time(seconds: float) -> float:
    """A deterministic search uses the same per-phase work limit on every machine."""
    return 2.0 if _work.get() is not None else seconds
