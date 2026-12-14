"""The college's fixed data files and how to read them.

Everything in ``college_optimizer/data/`` (the forecast method, the meeting patterns, the saved
study plans and the section templates) and the intake table named in ``forecast.json``
is read here and nowhere else. The university's data comes through
:mod:`college_optimizer.adapters.inputs` instead.
"""

import csv
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
"""The ``college_optimizer/`` folder: the paths in ``forecast.json`` start here."""
DATA = ROOT / 'data'


def read_json(path: Path) -> Any:
    """Load a JSON file as Python data; a broken file names itself in the error."""
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except ValueError as error:
        raise ValueError(f'{path}: {error}') from error


def forecast() -> dict:
    """``data/forecast.json``: how course demand is projected from the students per major."""
    return read_json(DATA / 'forecast.json')


def study_plans() -> dict:
    """``data/study_plans.json``: each major's saved study plan and its study paths.

    The forecast reuses them while the degree plans they were built from are unchanged
    (``plan_fingerprint``, ``study_path_fingerprint``). Building them again takes minutes
    and gives slightly different paths and demand.
    """
    return read_json(DATA / 'study_plans.json')


def meeting_patterns() -> dict:
    """``data/meeting_patterns.json``: the weekly meeting patterns a section can use."""
    return read_json(DATA / 'meeting_patterns.json')


def section_templates(forecast: dict) -> dict:
    """The historical section templates named by ``reference_source`` in ``forecast.json``."""
    return read_json(ROOT / forecast['reference_source'])


def intakes(forecast: dict) -> list[dict[str, str]]:
    """The intake table named by ``intake_source`` in ``forecast.json``."""
    return read_intakes(ROOT / forecast['intake_source'])


def read_intakes(path: Path) -> list[dict[str, str]]:
    """Read the admission counts for each major and semester from an intake CSV."""
    with open(path, encoding='utf-8-sig', newline='') as stream:
        return list(csv.DictReader(stream))
