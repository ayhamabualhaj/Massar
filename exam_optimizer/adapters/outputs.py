"""Write the exam schedule into massar_data/output/exam/."""

import csv
import os
import tempfile
from pathlib import Path

from exam_optimizer.core.calendar import DAY_NAMES, clock, weekday
from exam_optimizer.models.exams import Placement
from massar_data import output_folder

OUTPUT = output_folder('exam')


def _write(path: Path, header: list[str], rows: list[list]) -> Path:
    """Write the CSV next to its place and swap it in, so a reader never sees half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f'.{path.name}.', suffix='.tmp')
    try:
        with os.fdopen(handle, 'w', encoding='utf-8-sig', newline='') as stream:
            writer = csv.writer(stream, lineterminator='\n')
            writer.writerow(header)
            writer.writerows(rows)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
    return path


def _when(placement: Placement) -> list[str]:
    slot = placement.slot
    return [slot.day.isoformat(), DAY_NAMES[weekday(slot.day)], clock(slot.start), clock(slot.end)]


def write_schedule(kind: str, placements: list[Placement], folder: Path = OUTPUT) -> Path:
    """``<kind>_schedule.csv``: one row per exam, in time order."""
    rows = [
        [
            p.exam.code,
            p.exam.name,
            p.exam.students,
            *_when(p),
            '، '.join(f'{share.room_name} ({share.students})' for share in p.rooms),
        ]
        for p in placements
    ]
    header = ['رقم المادة', 'اسم المادة', 'عدد الطلبة', 'التاريخ', 'اليوم', 'من', 'إلى', 'القاعات']
    return _write(folder / f'{kind}_schedule.csv', header, rows)


def write_students(
    kind: str, placements: list[Placement], lists: dict[str, tuple[str, ...]], folder: Path = OUTPUT
) -> Path:
    """``<kind>_students.csv``: every student's exams, one row per exam, in time order."""
    by_code = {p.exam.code: p for p in placements}
    rows = []
    for student in sorted(lists):
        for p in sorted((by_code[code] for code in lists[student]), key=lambda p: p.slot.index):
            rows.append([student, p.exam.code, p.exam.name, *_when(p)])
    header = ['الطالب', 'رقم المادة', 'اسم المادة', 'التاريخ', 'اليوم', 'من', 'إلى']
    return _write(folder / f'{kind}_students.csv', header, rows)
