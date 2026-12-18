"""Stop a CP-SAT search when the process reaches its memory budget."""

import math
import threading
import time
from pathlib import Path

from ortools.sat.python import cp_model

from college_optimizer.core.shared.budget import configure_search

DEFAULT_MEMORY_MB = 16384


def memory_mb():
    """Current Linux process RSS, including the native solver allocation.

    A deliberate exception to the rule that core/ reads no files: /proc/self/status is the
    operating system's live memory figure for this process, not input data, and the search
    has to read it while it runs.
    """
    try:
        for line in Path('/proc/self/status').read_text().splitlines():
            if line.startswith('VmRSS:'):
                return int(line.split()[1]) / 1024
    except (OSError, ValueError):
        pass
    return 0


class _SectionHandoff(cp_model.CpSolverSolutionCallback):
    """Give later phases their turn once a section plan exists and its time share is up."""

    def __init__(self, handoff_at):
        super().__init__()
        self.handoff_at = handoff_at
        self.found = threading.Event()

    def is_due(self):
        return self.found.is_set() and time.monotonic() >= self.handoff_at

    def on_solution_callback(self):
        self.found.set()
        if self.is_due():
            self.stop_search()


def solve_with_memory_limit(solver, model, memory_limit_mb, *, handoff_at=None):
    """Stop search when observed process memory reaches the configured budget.

    This is a sampled guard, not an operating-system hard allocation limit.
    Sampling is available on Linux. A zero reading indicates unavailable RSS telemetry.
    """
    done = threading.Event()
    exceeded = threading.Event()
    peak = [memory_mb()]

    def monitor():
        """Sample memory usage while the solver runs and stop it if it reaches the limit."""
        while not done.is_set():
            peak[0] = max(peak[0], memory_mb())
            if peak[0] >= memory_limit_mb:
                exceeded.set()
                solver.stop_search()
            elif handoff and handoff.is_due():
                solver.stop_search()
            done.wait(0.1)

    if peak[0] >= memory_limit_mb:
        return cp_model.UNKNOWN, True, peak[0]
    configure_search(solver)
    # Deterministic work budgets must not depend on the speed of the machine.
    handoff = (
        _SectionHandoff(handoff_at)
        if handoff_at is not None and math.isfinite(solver.parameters.max_time_in_seconds)
        else None
    )
    watcher = threading.Thread(target=monitor, daemon=True)
    watcher.start()
    try:
        status = solver.solve(model, handoff)
    finally:
        done.set()
        watcher.join()
    return status, exceeded.is_set(), peak[0]
