"""Section grouping and schedule reconstruction shared by demand, planning, and reports."""

import math

from massar.project_data import read_data
from massar.records import Data, Record, Result


def course_types():
    """Course code to lab, field_training or graduation_project (``data/course_types.json``)."""
    return read_data('course_types.json')


def activity_type(section: Record) -> str | None:
    if not section.get('room_free_activity'):
        return None
    if section.get('activity_type'):
        return section['activity_type']
    # Older standalone inputs had no activity_type.
    return 'graduation_project' if 'مشروع تخرج' in section['name_ar'] else 'field_training'


def is_graduation_project(section: Record) -> bool:
    """Identify project sections that need small student groups but no classroom."""
    return activity_type(section) == 'graduation_project'


# Department rule: a team has at most five students. Supervising one team counts as one
# teaching hour, and a teacher supervises at most three teams (fifteen students).
PROJECT_GROUP_SIZE = 5
PROJECT_SUPERVISION_MINUTES = 60
PROJECT_TEAMS_PER_TEACHER = 3


def section_pool(section: Record, patterns: dict) -> tuple:
    """Identify interchangeable sections with the same course, delivery, room type and weekly minutes."""
    pattern = patterns[section['pattern_id']]
    return (
        section['course_code'],
        section['delivery'],
        section['room_requirement'],
        len(pattern['days']) * pattern['duration'],
    )


def planned_data(data: Data, result: Result) -> Data:
    """Reconstruct the chosen input for reporting or independent checking."""
    if 'planned_sections' not in result:
        return data
    return dict(
        data,
        sections=result['planned_sections'],
        groups=result['planned_groups'],
        shared_classes=[],
        section_pattern_options={},
    )


def minimum_enrollment(capacity, pool_demand, fill):
    """Fewest students an opened in-person section may hold in a room of ``capacity``.

    A section below ``fill`` (a fraction of the room's capacity) is closed and its
    students join another section. A course whose whole demand is smaller keeps one
    section, so no student loses the course.
    """
    if not fill:
        return 1 if pool_demand else 0
    return max(1, min(math.ceil(fill * capacity), pool_demand))


def all_supervision(data: Data, result: Result | None = None) -> list[Record]:
    """Hand-written rows from the input plus the rows chosen for this run."""
    return list(data.get('supervision', [])) + list((result or {}).get('supervision', []))


def with_result_supervision(data: Data, result: Result | None) -> Data:
    """The input as reports and checks see it once this run's supervisors are added."""
    if not (result or {}).get('supervision'):
        return data
    return dict(data, supervision=all_supervision(data, result))
