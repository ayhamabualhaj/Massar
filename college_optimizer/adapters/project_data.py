"""The college's fixed data files that both demand modes use, and how to read them.

``college_optimizer/data/`` holds the historical section templates, the weekly meeting
patterns and ``scheduling.json`` (which templates to use, the courses with estimated meeting
times, the search settings and the elective hours of every degree plan). The forecast's own files are in ``data/forecast/`` and are
read by :mod:`college_optimizer.adapters.forecast`. The university's data comes through
:mod:`college_optimizer.adapters.inputs` instead.
"""

import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
"""The ``college_optimizer/`` folder: the paths inside the data files start here."""
DATA = ROOT / 'data'


def read_json(path: Path) -> Any:
    """Load a JSON file as Python data; a broken file names itself in the error."""
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except ValueError as error:
        raise ValueError(f'{path}: {error}') from error


def scheduling() -> dict:
    """``data/scheduling.json``: the settings both demand modes use.

    The section templates to use, courses with estimated meeting times, the search settings
    (``solver_workers``, ``solver_route_limit``) and the elective hours every degree plan needs
    (``major_elective_credits``, ``university_elective_credits``; the student planner reads them too).
    """
    return read_json(DATA / 'scheduling.json')


def meeting_patterns() -> dict:
    """``data/meeting_patterns.json``: the weekly meeting patterns a section can use."""
    return read_json(DATA / 'meeting_patterns.json')


def section_templates(settings: dict) -> dict:
    """The historical section templates named by ``reference_source`` in ``settings``."""
    return read_json(ROOT / settings['reference_source'])
