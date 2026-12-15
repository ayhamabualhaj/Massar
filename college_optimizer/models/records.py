"""Names for the JSON-shaped records passed between the stages.

Inputs and results are saved as JSON and fingerprinted, so they stay plain dictionaries;
these names say which kind of dictionary a function expects or returns.
"""

from typing import Any

Data = dict[str, Any]
"""Scheduling input: rooms, patterns, sections, student groups, teachers and department rules."""

Context = dict[str, Any]
"""``Data`` checked and indexed for the solver by :func:`college_optimizer.core.shared.validation.prepare`."""

Result = dict[str, Any]
"""Solver result: status, assignments, validation, planned sections and diagnostics."""

Record = dict[str, Any]
"""One record: a section, a student group, a degree-plan course or a timetable row."""
