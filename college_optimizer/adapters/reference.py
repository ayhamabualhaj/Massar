"""The teaching reference both demand modes start from.

The reference is the list of sections the college can open this term, each with the rooms
and weekly meeting patterns it can use: the historical section templates, limited to the
courses switched on in ``massar_input/data/courses.json``, with estimated meeting times for
courses the templates lack and no rooms for projects and field training.
"""

from college_optimizer.adapters import inputs, project_data
from college_optimizer.core.shared.rooms import apply_room_inventory
from college_optimizer.core.shared.sections import SCHEDULED_CATEGORIES
from college_optimizer.core.shared.setup.estimated_meetings import with_estimated_meetings
from college_optimizer.core.shared.setup.room_free import with_room_free_activities
from college_optimizer.core.shared.weekdays import sunday_input
from college_optimizer.models.constants import FIELD_TRAINING, GRADUATION_PROJECT


def settings() -> dict:
    """The shared settings: ``data/scheduling.json`` plus the elective hours, course kinds and switches.

    The elective hours come from ``massar_input/data/programs.json``; ``field_training_course_codes``
    and ``room_free_course_codes`` from the course kinds, ``enabled_course_codes`` from the course
    switches in ``massar_input/data/courses.json``.
    """
    kinds = inputs.course_kinds()
    return dict(
        project_data.scheduling(),
        **inputs.elective_credits(),
        field_training_course_codes=sorted(c for c, kind in kinds.items() if kind == FIELD_TRAINING),
        room_free_course_codes=sorted(
            c for c, kind in kinds.items() if kind in (FIELD_TRAINING, GRADUATION_PROJECT)
        ),
        enabled_course_codes=enabled_course_codes(),
    )


def enabled_course_codes() -> list[str]:
    """The courses switched on (``offered``) in ``massar_input/data/courses.json``."""
    switches = inputs.course_switches()
    return sorted(code for code in switches if switches[code])


def add_course_requirements(reference, curriculum, meeting_codes, room_free_codes):
    """Add the meeting and room rules for courses with special teaching arrangements."""
    if meeting_codes:
        reference = with_estimated_meetings(
            reference, curriculum, meeting_codes, inputs.course_kinds(), project_data.meeting_patterns()
        )
    if room_free_codes:
        reference = with_room_free_activities(reference, curriculum, room_free_codes, inputs.course_kinds())
    return reference


def build_reference(settings, curriculum, rooms):
    """Build the list of enabled sections with the rooms and meeting patterns they can use."""
    reference = apply_room_inventory(sunday_input(project_data.section_templates(settings)), rooms)
    enabled = set(settings['enabled_course_codes'])
    reference = add_course_requirements(
        reference,
        curriculum,
        [code for code in (settings.get('estimated_meeting_courses') or []) if code in enabled],
        [code for code in (settings.get('room_free_course_codes') or []) if code in enabled],
    )
    reference['sections'] = [s for s in reference['sections'] if s['course_code'] in enabled]
    reference['course_catalog_scope'] = {
        'records': [r for r in curriculum['records'] if r['category'] in SCHEDULED_CATEGORIES]
    }
    return reference
