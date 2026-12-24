"""Keep one solver run inside its RAM limit. The exam and student planners search through it."""

import threading
from pathlib import Path


def memory_mb() -> float:
    """The RAM this process uses now, in MB; 0 where it cannot be read (only Linux has this file).

    A deliberate exception to the rule that core/ reads no files: /proc/self/status is the
    operating system's live figure for this process, not input data, and the search has to read
    it while it runs.
    """
    try:
        for line in Path('/proc/self/status').read_text().splitlines():
            if line.startswith('VmRSS:'):
                return int(line.split()[1]) / 1024
    except (OSError, ValueError):
        pass
    return 0


def solve_within(solver, model, ram_mb: float | None):
    """Solve ``model``, stopping the search when the process reaches ``ram_mb`` (None: no limit).

    Returns the solver's status and whether the RAM limit stopped it. The limit is approximate:
    RAM is measured ten times a second, so a search can pass it briefly.
    """
    if ram_mb is None:
        return solver.solve(model), False
    done, exceeded = threading.Event(), threading.Event()

    def watch():
        while not done.is_set():
            if memory_mb() >= ram_mb:
                exceeded.set()
                solver.stop_search()
            done.wait(0.1)

    watcher = threading.Thread(target=watch, daemon=True)
    watcher.start()
    try:
        status = solver.solve(model)
    finally:
        done.set()
        watcher.join()
    return status, exceeded.is_set()
