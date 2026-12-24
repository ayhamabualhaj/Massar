"""Labs meet once a week, for one hour, on Tuesday or Thursday; lectures in lab rooms are free."""

import copy
import unittest

from college_optimizer.adapters import project_data
from college_optimizer.core.shared.errors import InputError
from college_optimizer.core.shared.lab_days import move_labs_in_hint, with_lab_days
from college_optimizer.core.shared.scheduling.checker import inspect_solution
from college_optimizer.core.shared.scheduling.solver import solve
from college_optimizer.core.shared.sections import planned_data
from college_optimizer.core.shared.validation import prepare

TUESDAY, THURSDAY = 3, 5


def fixture():
    """One lab (L) and one lecture (C), both in the only room, a computer lab."""
    single = {f'D{day}': dict(days=[day], duration=60, starts=[510, 570]) for day in range(1, 6)}
    return dict(
        schema_version='2.0',
        teachers_enabled=False,
        rooms=[dict(id='R', name_ar='مختبر', type='computer_lab', capacity=40, blackouts=[])],
        patterns=dict(single, EVENING=dict(days=[3], duration=60, starts=[1080])),
        compatibility={'lecture': ['computer_lab'], 'computers': ['computer_lab'], 'online': []},
        sections=[
            dict(
                id=f'{code}_1',
                course_code=code,
                name_ar='مادة',
                section_number=1,
                status='scheduled',
                pattern_id='D1',
                delivery='in_person',
                room_requirement='computers',
                students=60 if code == 'L' else 20,
                source_start=510,
            )
            for code in ('L', 'C')
        ],
        groups=[],
        shared_classes=[],
        objective_weights=dict(
            group_idle_minutes=100, late_meeting_minutes=2, source_shift_minutes=1, parallel_same_start=30
        ),
        late_after=870,
    )


def days_by_course(data, result):
    sections = {s['id']: s['course_code'] for s in planned_data(data, result)['sections']}
    days = {}
    for a in result['assignments']:
        days.setdefault(sections[a['event_id']], []).append([m['day'] for m in a['meetings']])
    return days


class LabDayTests(unittest.TestCase):
    def test_the_rule_is_tuesday_and_thursday(self):
        self.assertEqual(project_data.meeting_patterns()['lab_days'], [TUESDAY, THURSDAY])

    def test_only_labs_are_moved_to_the_lab_days(self):
        original = fixture()
        before = copy.deepcopy(original)
        data = with_lab_days(original, {'L'}, [TUESDAY, THURSDAY])
        self.assertEqual(original, before)
        self.assertEqual(data['section_pattern_options'], {'L_1': ['D3', 'D5']})
        result = solve(data, seconds=5)
        self.assertTrue(result['has_solution'], result['diagnostics'])
        days = days_by_course(data, result)
        self.assertEqual(len(days['L']), 2)  # 60 students, 40 seats.
        self.assertTrue(all(day in ([TUESDAY], [THURSDAY]) for day in days['L']))
        self.assertEqual(days['C'], [[1]])  # A lecture in a lab room keeps its own day.

    def test_the_checker_refuses_a_lab_on_another_day(self):
        data = with_lab_days(fixture(), {'L'}, [TUESDAY, THURSDAY])
        data['sections'][0].update(students=20)
        for pattern, valid in (('D3', True), ('D5', True), ('D1', False), ('D4', False)):
            with self.subTest(pattern=pattern):
                data['sections'][0]['pattern_id'] = pattern
                day = data['patterns'][pattern]['days'][0]
                checked = inspect_solution(
                    prepare(data),
                    [
                        dict(
                            event_id=sid,
                            start=start,
                            room_id='R',
                            meetings=[dict(day=d, start=start, end=start + 60)],
                        )
                        for sid, start, d in (('L_1', 510, day), ('C_1', 570, 1))
                    ],
                )
                self.assertEqual(checked['valid'], valid, checked['errors'])

    def test_a_lab_day_needs_a_one_hour_pattern(self):
        data = fixture()
        del data['patterns']['D5']
        with self.assertRaisesRegex(InputError, 'lab day 5'):
            with_lab_days(data, {'L'}, [TUESDAY, THURSDAY])

    def test_the_previous_timetable_is_moved_to_the_lab_days(self):
        data = with_lab_days(fixture(), {'L'}, [TUESDAY, THURSDAY])
        old = [('L_a', 'L', 'D5'), ('L_b', 'L', 'D1'), ('C_a', 'C', 'D1')]
        hints = dict(
            planned_sections=[dict(id=i, course_code=c, pattern_id=p) for i, c, p in old],
            assignments=[dict(event_id=i, start=510, room_id='R', meetings=[]) for i, _, _ in old],
        )
        moved = move_labs_in_hint(data, hints)
        self.assertEqual([s['pattern_id'] for s in moved['planned_sections']], ['D5', 'D3', 'D1'])
        self.assertEqual(moved['assignments'][1]['meetings'], [dict(day=TUESDAY, start=510, end=570)])
        self.assertEqual(hints['planned_sections'][1]['pattern_id'], 'D1')

    def test_any_number_of_cores_is_accepted(self):
        data = with_lab_days(fixture(), {'L'}, [TUESDAY, THURSDAY])
        self.assertTrue(solve(dict(data, solver_workers=3), seconds=5)['has_solution'])


if __name__ == '__main__':
    unittest.main()
