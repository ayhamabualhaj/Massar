"""Write the exam schedule into massar_data/output/exam/<profile>/: one folder per profile (midterm, final...)."""

import csv
import io
import json
import os
import tempfile
from pathlib import Path

from exam_optimizer.core.calendar import DAY_NAMES, clock, weekday
from exam_optimizer.models.exams import Placement
from massar_data import output_folder

OUTPUT = output_folder('exam')
SCHEDULE = 'exam_schedule.csv'
SCHEDULE_JSON = 'exam_schedule.json'
OLD_SCHEDULE = 'schedule.csv'
"""The schedule's name before it was renamed: still read, so exams announced from it keep their times."""
COLUMNS = [
    'رقم المادة',
    'اسم المادة',
    'نوع الامتحان',
    'عدد الطلبة',
    'التاريخ',
    'اليوم',
    'من',
    'إلى',
    'القاعات',
]
EXAM_KIND = {True: 'حاسوب', False: 'ورقي'}


def _write(path: Path, text: str, encoding: str = 'utf-8') -> Path:
    """Write the file next to its place and swap it in, so a reader never sees half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f'.{path.name}.', suffix='.tmp')
    try:
        with os.fdopen(handle, 'w', encoding=encoding, newline='') as stream:
            stream.write(text)
        os.chmod(temporary, 0o644)  # A normal readable file, like the student side's.
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
    return path


def saved_times(profile: str, folder: Path = OUTPUT) -> dict[str, tuple[str, str]]:
    """Exam code -> (date, start) in the profile's saved ``exam_schedule.csv``; empty when there is none."""
    path = folder / profile / SCHEDULE
    if not path.is_file():
        path = folder / profile / OLD_SCHEDULE
    if not path.is_file():
        return {}
    with path.open(encoding='utf-8-sig', newline='') as stream:
        return {row['رقم المادة']: (row['التاريخ'], row['من']) for row in csv.DictReader(stream)}


def _when(slot) -> list[str]:
    return [slot.day.isoformat(), DAY_NAMES[weekday(slot.day)], clock(slot.start), clock(slot.end)]


def schedule_rows(placements: list[Placement]) -> list[dict]:
    """The exam schedule, one row per exam in time order, with the CSV's columns."""
    rows = []
    for p in placements:
        day, day_name, start, end = _when(p.slot)
        rows.append(
            {
                'رقم المادة': p.exam.code,
                'اسم المادة': p.exam.name,
                'نوع الامتحان': EXAM_KIND[p.exam.computer],
                'عدد الطلبة': p.exam.students,
                'التاريخ': day,
                'اليوم': day_name,
                'من': start,
                'إلى': end,
                'القاعات': '، '.join(f'{share.room_name} ({share.students})' for share in p.rooms),
            }
        )
    return rows


def schedule_json(placements: list[Placement]) -> list[dict]:
    """The CSV's rows without the course name, and the day as a number from 0 (Sunday) to 6 (Saturday)."""
    rows = schedule_rows(placements)
    for row, p in zip(rows, placements, strict=True):
        del row['اسم المادة']
        row['اليوم'] = weekday(p.slot.day)
    return rows


def write_schedule(profile: str, placements: list[Placement], folder: Path = OUTPUT) -> Path:
    """``<profile>/exam_schedule.csv``: :func:`schedule_rows`. It replaces the old name's file."""
    text = io.StringIO(newline='')
    writer = csv.writer(text, lineterminator='\n')
    writer.writerow(COLUMNS)
    writer.writerows(row.values() for row in schedule_rows(placements))
    path = _write(folder / profile / SCHEDULE, text.getvalue(), 'utf-8-sig')
    (folder / profile / OLD_SCHEDULE).unlink(missing_ok=True)
    return path


def write_schedule_json(profile: str, placements: list[Placement], folder: Path = OUTPUT) -> Path:
    """``<profile>/exam_schedule.json``: :func:`schedule_json`, next to the CSV."""
    text = json.dumps(schedule_json(placements), ensure_ascii=False, indent=1) + '\n'
    return _write(folder / profile / SCHEDULE_JSON, text)
