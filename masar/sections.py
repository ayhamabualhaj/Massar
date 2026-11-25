"""Section grouping and schedule reconstruction shared by demand, planning, and reports."""


import math
import json
from pathlib import Path


def course_types():
    path = Path(__file__).resolve().parents[1] / 'settings/course_types.json'
    return json.loads(path.read_text(encoding='utf-8'))


def activity_type(section):
    if not section.get('room_free_activity'):
        return None
    if section.get('activity_type'):
        return section['activity_type']
    # Older standalone inputs had no activity_type.
    return 'graduation_project' if 'مشروع تخرج' in section['name_ar'] else 'field_training'



def section_pool(section, patterns):
    """Identify interchangeable sections with the same course, delivery, room type and weekly minutes."""
    pattern = patterns[section['pattern_id']]
    return (section['course_code'], section['delivery'],
            section['room_requirement'], len(pattern['days']) * pattern['duration'])


def planned_data(data, result):
    """Reconstruct the chosen input for reporting or independent checking."""
    if 'planned_sections' not in result:
        return data
    return dict(data, sections=result['planned_sections'],
                groups=result['planned_groups'], shared_classes=[], section_pattern_options={})


def minimum_enrollment(capacity, pool_demand, fill):
    """Fewest students an opened in-person section may hold in a room of ``capacity``.

    A section below ``fill`` (a fraction of the room's capacity) is closed and its
    students join another section. A course whose whole demand is smaller keeps one
    section, so no student loses the course.
    """
    if not fill:
        return 1 if pool_demand else 0
    return max(1, min(math.ceil(fill * capacity), pool_demand))
