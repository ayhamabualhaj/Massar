"""Read ``massar_data/input/``, check every file against the contract, and check the files against each other."""

import hashlib
import json
import os
from functools import cache
from pathlib import Path

from pydantic import ValidationError

from massar_data.models.contract import (
    EXAMS_FILE,
    FILES,
    LIMITS_FILE,
    SCHEMA_VERSION,
    STUDENT_FILE,
    CoursesFile,
    ExamProfile,
    ExamsFile,
    InputData,
    Limits,
    LimitsFile,
    MajorStudents,
    MajorStudentsFile,
    OutsideSection,
    OutsideSectionsFile,
    ProgramsFile,
    RoomsFile,
    RulesFile,
    StudentFile,
    StudentsFile,
    TeachersFile,
)

DEFAULT_FOLDER = Path(__file__).resolve().parents[1] / 'input'
"""The data files, next to this package. ``MASSAR_INPUT`` points somewhere else."""

OUTPUT_FOLDER = Path(__file__).resolve().parents[1] / 'output'
"""What the optimizers publish: ``output/college/`` (the timetable) and ``output/student/`` (a student's schedule)."""


def output_folder(name: str) -> Path:
    """The folder one optimizer publishes into: ``output_folder('college')`` or ``output_folder('student')``."""
    return OUTPUT_FOLDER / name


DEMAND_FILES = ('students.json', 'programs.json', 'courses.json', 'outside_sections.json')
"""The input files each student's courses are worked out from."""


def newer_inputs(output: Path, names: tuple[str, ...], grace_seconds: float = 0) -> list[Path]:
    """The input files changed after ``output`` was written: ``output`` may be out of date.

    ``grace_seconds`` allows for a new clone, where Git writes every file within a few seconds.
    """
    written = output.stat().st_mtime + grace_seconds
    return [path for path in (input_folder() / name for name in names) if path.stat().st_mtime > written]


class InputError(ValueError):
    """The input folder does not match the contract. The message names the file and the record."""


def input_folder(folder: Path | str | None = None) -> Path:
    """The folder to read: the argument, else ``$MASSAR_INPUT``, else ``massar_data/input/``."""
    return Path(folder or os.environ.get('MASSAR_INPUT') or DEFAULT_FOLDER).expanduser().resolve()


def _json(path: Path):
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        raise InputError(f'{path}: missing.') from None
    try:
        return json.loads(raw.decode('utf-8-sig')), raw
    except ValueError as error:
        raise InputError(f'{path}: not valid JSON ({error}).') from None


def _read(folder: Path, name: str, model=None):
    path = folder / name
    document, raw = _json(path)
    version = document.get('schema_version') if isinstance(document, dict) else None
    if version != SCHEMA_VERSION:
        raise InputError(f'{path}: schema_version must be {SCHEMA_VERSION}, not {version!r}.')
    return _validate(path, document, model or FILES[name]), raw


def _validate(path: Path, document, model):
    try:
        return model.model_validate(document)
    except ValidationError as error:
        problems = '\n'.join(
            f'  {".".join(str(part) for part in item["loc"])}: {item["msg"]}' for item in error.errors()[:20]
        )
        more = f'\n  ... and {error.error_count() - 20} more' if error.error_count() > 20 else ''
        raise InputError(f'{path}: {error.error_count()} problem(s):\n{problems}{more}') from None


def _unique(name: str, kind: str, ids: list[str]) -> None:
    seen = set()
    for value in ids:
        if value in seen:
            raise InputError(f'{name}: duplicate {kind} {value!r}.')
        seen.add(value)


def _check_outside_sections(courses, sections: list[OutsideSection]) -> None:
    """Every outside section is of a course another faculty teaches, and its number is unique."""
    known = {c.code: c for c in courses}
    _unique('outside_sections.json', 'section', [f'{s.course_code} {s.section_number}' for s in sections])
    for section in sections:
        where = f'outside_sections.json: {section.course_code} section {section.section_number}'
        course = known.get(section.course_code)
        if course is None:
            raise InputError(f'{where}: the course is not in courses.json.')
        if not course.outside_department:
            raise InputError(f'{where}: the course has no outside_department in courses.json.')


def _check_student(where: str, student, courses, programs) -> None:
    """The student's major and every course they name exist."""
    if student.program_id not in programs:
        raise InputError(f'{where}: unknown program_id {student.program_id!r}.')
    for attempt in student.previously_enrolled:
        if attempt.course_code not in courses:
            raise InputError(f'{where}: course {attempt.course_code} is not in courses.json.')
    for code in student.settings.requested_courses + student.settings.demanding:
        if code not in courses:
            raise InputError(f'{where}: settings name course {code}, which is not in courses.json.')


def _check_links(courses, programs, students, teachers, rooms, major_students: list[MajorStudents]) -> None:
    """IDs are unique, and every reference points at something that exists."""
    _unique('courses.json', 'course code', [c.code for c in courses])
    _unique('programs.json', 'program_id', [p.program_id for p in programs])
    _unique('students.json', 'student_id', [s.student_id for s in students])
    _unique('teachers.json', 'teacher_id', [t.teacher_id for t in teachers])
    _unique('rooms.json', 'room_id', [r.room_id for r in rooms])
    known = {c.code: c for c in courses}
    planned = set()
    for program in programs:
        where = f'programs.json: {program.program_id}'
        _unique(where, 'course', [item.code for item in program.courses])
        for item in program.courses:
            if item.code not in known:
                raise InputError(f'{where}: course {item.code} is not in courses.json.')
            planned.add(item.code)
            for requirement in item.prerequisites:
                if requirement.code not in known:
                    raise InputError(
                        f'{where}: {item.code} needs {requirement.code}, which is not in courses.json.'
                    )
    unplanned = sorted(set(known) - planned)
    if unplanned:
        raise InputError(f'courses.json: courses in no study plan: {unplanned}.')
    programs_by_id = {p.program_id for p in programs}
    for student in students:
        _check_student(f'students.json: {student.student_id}', student, known, programs_by_id)
    if not any(t.active for t in teachers):
        raise InputError('teachers.json: at least one active teacher is required.')
    for teacher in teachers:
        where = f'teachers.json: {teacher.teacher_id} {teacher.name}'
        _unique(where, 'course', teacher.courses)
        for code in teacher.courses:
            course = known.get(code)
            if course is None or not course.scheduled_by_college:
                raise InputError(f'{where}: {code} is not a course the college schedules.')
    _unique('major_students.json', 'program_id', [m.program_id for m in major_students])
    counted = {m.program_id for m in major_students}
    unknown = sorted(counted - programs_by_id)
    if unknown:
        raise InputError(f'major_students.json: unknown programs {unknown}.')
    missing = sorted(programs_by_id - counted)
    if missing:
        raise InputError(f'major_students.json: no row for {missing}.')
    if not sum(m.students for m in major_students):
        raise InputError('major_students.json: at least one student is required.')


def load_input(folder: Path | str | None = None) -> InputData:
    """Read and check every file of the input folder. Raises :class:`InputError` on the first problem."""
    return _load(input_folder(folder))


@cache
def _load(folder: Path) -> InputData:
    parsed, digest = {}, hashlib.sha256()
    for name in FILES:
        parsed[name], raw = _read(folder, name)
        digest.update(name.encode() + b'\0' + hashlib.sha256(raw).digest())
    courses: CoursesFile = parsed['courses.json']
    programs: ProgramsFile = parsed['programs.json']
    students: StudentsFile = parsed['students.json']
    teachers: TeachersFile = parsed['teachers.json']
    rooms: RoomsFile = parsed['rooms.json']
    rules: RulesFile = parsed['rules.json']
    majors: MajorStudentsFile = parsed['major_students.json']
    outside: OutsideSectionsFile = parsed['outside_sections.json']
    _check_links(
        courses.courses,
        programs.programs,
        students.students,
        teachers.teachers,
        rooms.rooms,
        majors.major_students,
    )
    _check_outside_sections(courses.courses, outside.outside_sections)
    return InputData(
        folder,
        tuple(courses.courses),
        tuple(programs.programs),
        tuple(students.students),
        tuple(teachers.teachers),
        tuple(rooms.rooms),
        rules.rules,
        tuple(majors.major_students),
        tuple(outside.outside_sections),
        digest.hexdigest(),
    )


def load_exams(folder: Path | str | None = None) -> dict[str, ExamProfile]:
    """Read and check ``exams.json``: the exam profiles by name. Raises :class:`InputError`.

    Read apart from :func:`load_input`: only the exam planner needs it, and the timetable's
    fingerprint does not change when an exam date does.
    """
    exams, _ = _read(input_folder(folder), EXAMS_FILE, ExamsFile)
    known = {course.code for course in load_input(folder).courses}
    for name, profile in exams.profiles.items():
        unknown = sorted(set(profile.computer_exams) - known)
        if unknown:
            raise InputError(f'{EXAMS_FILE}: {name}: computer_exams not in courses.json: {unknown}.')
    return exams.profiles


def check_student_file(folder: Path | str | None = None) -> StudentFile | None:
    """Check ``student.json``, the one student whose week is planned; ``None`` when there is none.

    Apart from :func:`load_input`, so it is not part of the fingerprint. Raises :class:`InputError`.
    """
    path = input_folder(folder) / STUDENT_FILE
    if not path.is_file():
        return None
    student = _validate(path, _json(path)[0], StudentFile)
    data = load_input(folder)
    _check_student(
        STUDENT_FILE, student, {c.code for c in data.courses}, {p.program_id for p in data.programs}
    )
    return student


def load_limits(folder: Path | str | None = None) -> Limits:
    """Read and check ``limits.json``: the cores, RAM and time each optimizer may use.

    Every limit left out takes its default, and so does the whole file when it is missing.
    Raises :class:`InputError` when a limit is wrong.
    """
    folder = input_folder(folder)
    if not (folder / LIMITS_FILE).is_file():
        return Limits()
    return _read(folder, LIMITS_FILE, LimitsFile)[0].limits


def usable_cores(cores: int) -> int:
    """``cores``, or all this computer has when that is fewer."""
    return min(cores, os.cpu_count() or 1)
