"""Read the fixed project data in ``data/``: course types, outside courses and meeting patterns."""

import json
from pathlib import Path
from typing import Any

DATA = Path(__file__).resolve().parents[1] / 'data'


def read_data(name: str) -> Any:
    """Load ``data/<name>`` as Python data."""
    return json.loads((DATA / name).read_text(encoding='utf-8'))
