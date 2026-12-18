"""The courses the college schedules that this term's timetable does not offer, and why."""

from collections import defaultdict

from college_optimizer.core.shared.sections import course_majors
from college_optimizer.models.constants import SCHEDULED

NOT_ACTIVE = 'غير مفعّلة'  # offered is false in massar_input/data/courses.json
LOW_STUDENTS = 'عدد طلبة قليل'  # closed by minimum_course_fill_percent
NO_STUDENTS = 'لا يوجد طلبة'  # offered, but no student needs it this term
DID_NOT_FIT = 'لم تتسع لها الجداول'  # requested, but every student missed it (students_may_miss_courses)
COLUMNS = ['رقم المادة', 'اسم المادة', 'عدد الطلبة', 'السبب', 'الفئة']


def not_offered_rows(courses, data, result):
    """One row per course the college schedules with no section in the published timetable.

    ``courses`` are the college's courses (each with ``code``, ``name`` and ``offered``).

    The students column is those who asked for the course (blank for a course switched off,
    which nobody can ask for).
    """
    requested = defaultdict(int)
    for section in data['sections']:
        if section.get('students') and (section['status'] == SCHEDULED or section.get('room_free_activity')):
            requested[section['course_code']] += section['students']
    closed = defaultdict(int)
    for row in data.get('closed_courses', []):
        closed[row['course_code']] += row['students']
    planned = result.get('planned_sections', data['sections']) if result.get('has_solution') else []
    offered = {s['course_code'] for s in planned if s.get('students')}
    if result.get('has_solution'):
        # Projects and field training have no planned section; they are offered when anyone asked.
        offered |= {
            s['course_code'] for s in data['sections'] if s.get('room_free_activity') and s.get('students')
        }
    majors = course_majors(data)
    rows = []
    for course in courses:
        code = course.code
        if code in offered:
            continue
        if not course.offered:
            reason, students = NOT_ACTIVE, ''
        elif closed[code]:
            reason, students = LOW_STUDENTS, closed[code]
        elif requested[code]:
            reason, students = DID_NOT_FIT, requested[code]
        else:
            reason, students = NO_STUDENTS, 0
        rows.append(
            {
                'رقم المادة': code,
                'اسم المادة': course.name,
                'عدد الطلبة': students,
                'السبب': reason,
                'الفئة': majors.get(code, 'غير محدد في الخطط الدراسية'),
            }
        )
    order = {LOW_STUDENTS: 0, DID_NOT_FIT: 1, NO_STUDENTS: 2, NOT_ACTIVE: 3}
    return sorted(rows, key=lambda row: (order[row['السبب']], row['رقم المادة']))
