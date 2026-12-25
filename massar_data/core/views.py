"""The input in the shapes both optimizers already work with.

The optimizers grew up reading the degree-plan JSON and the settings CSVs. These functions
turn the checked :class:`InputData` into those same shapes, so the logic inside the optimizers
does not need to know where the data came from.
"""

from massar_data.models.contract import InputData

SCHEDULING_SCOPE = ('كلية إجباري', 'تخصص إجباري', 'تخصص اختياري')
"""The plan categories the college timetable covers; university courses are scheduled elsewhere."""


def curriculum(data: InputData) -> dict:
    """The study plans as one record per program and course, in plan order.

    Each record carries ``program_id``, ``program_name``, ``plan_year``, ``course_code``,
    ``course_name``, ``credit_hours``, ``category``, ``elective_basket`` (``''`` for none),
    ``requirements`` (``course_code``, ``concurrent_allowed``, ``course_name``) and
    ``minimum_completed_hours``.
    """
    courses = {course.code: course for course in data.courses}
    records = []
    for program in data.programs:
        for item in program.courses:
            course = courses[item.code]
            records.append(
                dict(
                    program_id=program.program_id,
                    program_name=program.name,
                    plan_year=program.plan_year,
                    course_code=item.code,
                    course_name=course.name,
                    credit_hours=course.credit_hours,
                    category=item.category,
                    elective_basket=item.elective_basket or '',
                    requirements=[
                        dict(
                            course_code=need.code,
                            concurrent_allowed=need.concurrent_allowed,
                            course_name=courses[need.code].name,
                        )
                        for need in item.prerequisites
                    ],
                    minimum_completed_hours=item.minimum_completed_hours,
                )
            )
    return dict(
        records=records, scheduling_scope=list(SCHEDULING_SCOPE), source='massar_data/input/programs.json'
    )


def elective_credits(data: InputData) -> dict[str, dict[str, int]]:
    """Program -> the elective hours its degree needs: ``major_elective_credits`` and
    ``university_elective_credits``."""
    return {
        program.program_id: dict(
            major_elective_credits=program.major_elective_credits,
            university_elective_credits=program.university_elective_credits,
        )
        for program in data.programs
    }


def course_kinds(data: InputData) -> dict[str, str]:
    """Course code -> lab, field_training or graduation_project. Lectures are left out; by code."""
    return {
        course.code: course.kind
        for course in sorted(data.courses, key=lambda course: course.code)
        if course.kind != 'lecture'
    }


def outside_courses(data: InputData) -> dict[str, str]:
    """Course code -> department, for the courses other faculties teach (used by the student planner)."""
    return {
        course.code: course.outside_department
        for course in sorted(data.courses, key=lambda course: course.code)
        if course.outside_department
    }


def outside_sections(data: InputData) -> list[dict]:
    """The sections other faculties teach for the college's students, in file order, with the
    course name added (``course_name``). Used by the student planner."""
    names = {course.code: course.name for course in data.courses}
    return [
        dict(section.model_dump(), course_name=names[section.course_code])
        for section in data.outside_sections
    ]


def college_courses(data: InputData) -> list:
    """The courses the college timetables, in file order."""
    return [course for course in data.courses if course.scheduled_by_college]


def student_records(data: InputData) -> list[tuple[str, dict]]:
    """Every student as (student_id, record), in file order. The record has the old student-file keys."""
    return [
        (
            student.student_id,
            dict(
                program_id=student.program_id,
                previously_enrolled=[
                    dict(course_code=attempt.course_code, status=attempt.status)
                    for attempt in student.previously_enrolled
                ],
            ),
        )
        for student in data.students
    ]


def student_settings(data: InputData) -> dict[str, dict]:
    """Each student's own choices (``settings``), by student_id. Every setting is there; a
    preference holds only the fields its kind uses.

    Kept apart from ``student_records``: the college's demand and the timetable check use the
    records alone, and only the planner of one student's week adds these.
    """
    return {
        student.student_id: student.settings.model_dump(exclude_unset=True)
        for student in data.students
    }


def rules(data: InputData) -> dict:
    """The college's rules as a plain dictionary (time limit, term, load switches, demand source...)."""
    return data.rules.model_dump()


def major_totals(data: InputData) -> dict[str, int]:
    """Students per major (program_id -> students), used by the forecast."""
    return {row.program_id: row.students for row in data.major_students}
