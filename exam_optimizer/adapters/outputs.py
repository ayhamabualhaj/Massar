"""Write the exam schedule into massar_data/output/exam/<profile>/: one folder per profile (midterm, final...)."""

import csv
import os
import tempfile
from collections import defaultdict
from pathlib import Path

from exam_optimizer.core.calendar import DAY_NAMES, clock, weekday
from exam_optimizer.models.exams import Placement, Room
from massar_data import output_folder

OUTPUT = output_folder('exam')
SCHEDULE = 'exam_schedule.csv'
OLD_SCHEDULE = 'schedule.csv'
"""The schedule's name before it was renamed: still read, so exams announced from it keep their times."""
EXAM_KIND = {True: 'حاسوب', False: 'ورقي'}


def _write(path: Path, header: list[str], rows: list[list]) -> Path:
    """Write the CSV next to its place and swap it in, so a reader never sees half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f'.{path.name}.', suffix='.tmp')
    try:
        with os.fdopen(handle, 'w', encoding='utf-8-sig', newline='') as stream:
            writer = csv.writer(stream, lineterminator='\n')
            writer.writerow(header)
            writer.writerows(rows)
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


def write_schedule(profile: str, placements: list[Placement], folder: Path = OUTPUT) -> Path:
    """``<profile>/exam_schedule.csv``: one row per exam, in time order. It replaces the old name's file."""
    rows = [
        [
            p.exam.code,
            p.exam.name,
            EXAM_KIND[p.exam.computer],
            p.exam.students,
            *_when(p.slot),
            '، '.join(f'{share.room_name} ({share.students})' for share in p.rooms),
        ]
        for p in placements
    ]
    header = [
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
    path = _write(folder / profile / SCHEDULE, header, rows)
    (folder / profile / OLD_SCHEDULE).unlink(missing_ok=True)
    return path


def write_rooms(profile: str, placements: list[Placement], rooms: list[Room], folder: Path = OUTPUT) -> Path:
    """``<profile>/rooms.csv``: every room in use at every time, with the exams sharing it."""
    capacity = {room.room_id: room.capacity for room in rooms}
    used = defaultdict(list)
    for p in placements:
        for share in p.rooms:
            used[p.slot.index, share.room_id].append((p, share))
    rows = []
    for (_, room_id), shares in sorted(used.items()):
        slot = shares[0][0].slot
        rows.append(
            [
                *_when(slot),
                shares[0][1].room_name,
                capacity[room_id],
                sum(share.students for _, share in shares),
                '، '.join(f'{p.exam.code} {p.exam.name} ({share.students})' for p, share in shares),
            ]
        )
    header = ['التاريخ', 'اليوم', 'من', 'إلى', 'القاعة', 'السعة', 'عدد الطلبة', 'الامتحانات']
    return _write(folder / profile / 'rooms.csv', header, rows)


def write_students(
    profile: str, placements: list[Placement], lists: dict[str, tuple[str, ...]], folder: Path = OUTPUT
) -> Path:
    """``<profile>/students.csv``: every student's exams, one row per exam, in time order."""
    by_code = {p.exam.code: p for p in placements}
    rows = []
    for student in sorted(lists):
        for p in sorted((by_code[code] for code in lists[student]), key=lambda p: p.slot.index):
            rows.append([student, p.exam.code, p.exam.name, *_when(p.slot)])
    header = ['الطالب', 'رقم المادة', 'اسم المادة', 'التاريخ', 'اليوم', 'من', 'إلى']
    return _write(folder / profile / 'students.csv', header, rows)
