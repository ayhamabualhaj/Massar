"""Teacher settings, outside-IT courses, and teacher assignment on the large-scenario planner."""

import copy
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from test_planning import fixture

from college_optimizer.adapters import inputs
from college_optimizer.core.shared.errors import InputError
from college_optimizer.core.shared.scheduling.checker import inspect_solution
from college_optimizer.core.shared.scheduling.solver import solve
from college_optimizer.core.shared.sections import planned_data
from college_optimizer.core.shared.setup.teachers import with_teachers
from college_optimizer.core.shared.validation import prepare
from massar_data.testing import using_input, write_input

ROOT = Path(__file__).resolve().parents[1]
MATH = dict(code='0612102', name='Math', credit_hours=3, scheduled_by_college=True, offered=True, room='both')
CALCULUS = dict(code='0302106', name='Calculus', credit_hours=3, outside_department='science')


DEFAULT_SWITCHES = dict(extra_only_after_every_base_load_is_full=True, extra_hours_shared_evenly=True)
"""The two load switches at their defaults (see Rules in massar_data/models/contract.py)."""


def _teacher(tid, rank='مدرس', courses=(), **fields):
    return dict(teacher_id=tid, name=tid, active=True, rank=rank, courses=list(courses), **fields)


def _staff(teachers):
    """The teachers read from an input with one faculty course (Math) and one taught outside IT (Calculus)."""
    with tempfile.TemporaryDirectory() as folder:
        with using_input(write_input(folder, courses=[MATH, CALCULUS], teachers=teachers)):
            return inputs.teachers(DEFAULT_SWITCHES)


class TeacherSettingsTests(unittest.TestCase):
    def test_courses_list_controls_which_teacher_can_be_assigned(self):
        data = fixture((10,))
        data['sections'][0]['course_code'] = '0612102'
        selected = with_teachers(data, _staff([_teacher('A', 'دكتور'), _teacher('B', courses=['0612102'])]))
        result = solve(selected, plan_sections=False, optimize=False)
        self.assertEqual(result['assignments'][0]['teacher_id'], 'B')
        with self.assertRaisesRegex(InputError, '0612102: no active teacher selected'):
            with_teachers(data, _staff([_teacher('A', 'دكتور'), _teacher('B')]))
        with self.assertRaisesRegex(InputError, '0302106 is not a course the college schedules'):
            _staff([_teacher('A', 'دكتور', courses=['0302106'])])

    def test_project_input_lists_the_real_active_teachers(self):
        staff = inputs.teachers(inputs.rules())
        names = {t['name_ar'] for t in staff['teachers']}
        self.assertEqual(len(staff['teachers']), 23)
        self.assertNotIn('هـ . ت', names)
        self.assertTrue(all(ids for ids in staff['qualifications'].values()))
        # One course with two codes: its teacher lists both.
        self.assertEqual(staff['qualifications']['0615334'], ['T03'])
        self.assertEqual(staff['qualifications']['0615434'], ['T03'])

    def test_inactive_teachers_and_limits(self):
        staff = _staff(
            [
                _teacher('A', 'دكتور', ['0612102'], max_extra_hours=0),
                dict(_teacher('B', courses=['0612102']), active=False),
            ]
        )
        self.assertEqual([t['id'] for t in staff['teachers']], ['A'])
        self.assertEqual(staff['teachers'][0]['max_weekly_minutes'], 720)  # doctor: 12 h base, no extra
        self.assertEqual(staff['qualifications'], {'0612102': ['A']})

    def test_teachers_who_do_not_want_extra_hours_teach_their_base_only(self):
        staff = _staff(
            [
                _teacher('A', courses=['0612102'], max_extra_hours=6, wants_extra_hours=True),
                _teacher('B', courses=['0612102'], max_extra_hours=6, wants_extra_hours=False),
                _teacher('C', courses=['0612102'], max_extra_hours=6),
            ]
        )
        limits = {t['id']: (t['max_extra_minutes'], t['max_weekly_minutes']) for t in staff['teachers']}
        self.assertEqual(limits, {'A': (360, 1260), 'B': (0, 900), 'C': (360, 1260)})  # missing = wants

    def test_invalid_teachers_are_rejected(self):
        for change in [
            dict(active=2),
            dict(active='1'),
            dict(base_weekly_hours='abc'),
            dict(rank='بروف'),
            dict(wants_extra_hours=2),
            dict(base_weekly_hours=61),
            dict(courses=['0699999']),
            dict(courses=['0612102', '0612102']),
            dict(hours=3),
        ]:
            with self.subTest(change=change), self.assertRaises(InputError):
                _staff([dict(_teacher('A'), **change)])

    def test_at_least_one_active_teacher(self):
        with self.assertRaisesRegex(InputError, 'at least one active teacher'):
            _staff([dict(_teacher('A'), active=False)])


def _staffed(data, teachers, qualifications=None):
    staff = dict(
        teachers=[dict(id=t, name_ar=t, blackouts=[], max_weekly_minutes=None) for t in teachers],
        qualifications=qualifications or {},
        source='test',
    )
    return with_teachers(data, staff)


class TeacherAssignmentTests(unittest.TestCase):
    def test_courses_without_qualifications_are_open_to_any_teacher(self):
        data = fixture((20,))
        staffed = _staffed(data, ['A', 'B'], {'C': ['B']})
        sections = {s['id']: s for s in staffed['sections']}
        self.assertEqual(sections['C_1']['teacher_ids'], ['B'])
        data['sections'][0]['course_code'] = 'X'
        self.assertEqual(
            _staffed(data, ['A', 'B'], {'C': ['B']})['teacher_assignment']['courses_any_teacher'], ['X']
        )

    def _large(self):
        data = fixture((240,), capacity=100)
        data['groups'] = [
            dict(id=f'G{i}', students=60, section_ids=['C_1'], splittable=True) for i in range(4)
        ]
        data['solver_workers'] = 1
        return data

    def test_large_scenario_with_teachers_uses_the_compact_planner_and_assigns_teachers(self):
        result = solve(_staffed(self._large(), ['A', 'B', 'C']), seconds=10)
        self.assertTrue(result['has_solution'], result['diagnostics'])
        self.assertTrue(result['mode'].startswith('minimum_sections_compact'))
        self.assertTrue(all(a['teacher_id'] in ('A', 'B', 'C') for a in result['assignments']))
        self.assertEqual(result['validation']['hard_rule_violations'], 0)

    def test_unstaffable_sections_are_not_reported_as_a_timetable(self):
        data = self._large()
        data['patterns']['P']['starts'] = [510]  # all three sections must run at once
        data['rooms'] += [
            dict(id=f'R{i}', name_ar='قاعة', type='classroom', capacity=100, blackouts=[]) for i in (2, 3)
        ]
        # The section search already sees that one teacher cannot teach three
        # sections at once, so no plan (and no timetable) is reported.
        result = solve(_staffed(data, ['A']), seconds=10)
        self.assertFalse(result['has_solution'])

    def test_a_section_without_a_teacher_only_when_switched_on(self):
        # One teacher, two sections that must run at the same time.
        data = fixture((10, 10))
        data['patterns']['P']['starts'] = [510]
        data['rooms'].append(dict(id='R2', name_ar='قاعة', type='classroom', capacity=40, blackouts=[]))
        data = _staffed(data, ['A'])
        self.assertFalse(solve(data, seconds=5, plan_sections=False)['has_solution'])
        data['sections_may_have_no_teacher'] = True
        for optimize in (True, False):
            result = solve(data, seconds=5, plan_sections=False, optimize=optimize)
            self.assertTrue(result['has_solution'], result['diagnostics'])
            self.assertEqual(sorted(a['teacher_id'] or '-' for a in result['assignments']), ['-', 'A'])
            self.assertEqual(result['validation']['metrics']['sections_without_teacher'], 1)

    def test_section_search_respects_combined_teacher_hours(self):
        # 240 students fit in three 100-seat sections or four 60-seat sections; each
        # section is 120 minutes. One teacher limited to 6 hours can staff only three.
        data = self._large()
        data['rooms'].append(dict(id='SMALL', name_ar='قاعة', type='classroom', capacity=60, blackouts=[]))
        staffed = _staffed(data, ['A'])
        staffed['teachers'][0]['max_weekly_minutes'] = 360
        result = solve(staffed, seconds=10)
        self.assertTrue(result['has_solution'], result['diagnostics'])
        self.assertLessEqual(len(result['planned_sections']), 3)
        staffed['teachers'][0]['max_weekly_minutes'] = 200
        failed = solve(staffed, seconds=10)
        self.assertFalse(failed['has_solution'])

    def test_single_teacher_sections_are_never_planned_at_the_same_time(self):
        data = self._large()
        data['patterns']['P']['starts'] = [510, 570]
        data['rooms'] += [dict(id='R2', name_ar='قاعة', type='classroom', capacity=100, blackouts=[])]
        # Three 100-seat sections are needed but only two start times exist, so one
        # teacher cannot staff them: the search must not report a plan that clashes.
        result = solve(_staffed(data, ['A']), seconds=10)
        self.assertFalse(result['has_solution'])
        result = solve(_staffed(data, ['A', 'B']), seconds=10)
        self.assertTrue(result['has_solution'], result['diagnostics'])

    def test_plan_from_looser_teacher_limits_is_only_a_starting_point(self):
        from college_optimizer.core.shared.scheduling.planning import solve_sections

        data = self._large()
        data['rooms'].append(dict(id='SMALL', name_ar='قاعة', type='classroom', capacity=60, blackouts=[]))
        data['patterns']['P']['starts'] = [510, 570, 630, 690]
        strict = _staffed(copy.deepcopy(data), ['A'])
        strict['teachers'][0]['max_weekly_minutes'] = 360  # three 120-minute sections at most
        # Built while the 100-seat room was closed: four 60-seat sections, too many for A.
        loose = copy.deepcopy(strict)
        loose['teachers'][0]['max_weekly_minutes'] = None
        loose['rooms'][0]['blackouts'] = [dict(day=day, start=0, end=1439) for day in (1, 3)]
        first = solve_sections(loose, seconds=10)
        self.assertTrue(first['has_solution'], first['diagnostics'])
        self.assertEqual(len(first['planned_sections']), 4)
        second = solve_sections(strict, seconds=10, hints=first)
        self.assertEqual(second['search_statistics']['incumbent_hint_applied'], 'partial')
        self.assertTrue(second['has_solution'], second['diagnostics'])
        self.assertEqual(len(second['planned_sections']), 3)

    def test_previous_sections_are_restaffed_when_no_new_plan_is_found(self):
        from college_optimizer.core.shared.scheduling.planning import _restaff_previous

        data = self._large()
        previous = solve(data, seconds=10)  # A plan made before teachers were set.
        self.assertTrue(previous['has_solution'], previous['diagnostics'])
        staffed = _staffed(data, ['A', 'B', 'C'])
        result = dict(
            mode='minimum_sections_compact',
            has_solution=False,
            diagnostics=[],
            required_sections_lower_bound=3,
        )
        _restaff_previous(staffed, previous, result, 10, 1, False)
        self.assertTrue(result['has_solution'], result['diagnostics'])
        self.assertTrue(result['validation']['valid'])
        self.assertTrue(all(a['teacher_id'] in 'ABC' for a in result['assignments']))
        # Different student numbers: the previous sections no longer fit and are not used.
        changed = _staffed(
            dict(
                data,
                groups=[dict(g, students=50) for g in data['groups']],
                sections=[dict(s, students=200) for s in data['sections']],
            ),
            ['A', 'B', 'C'],
        )
        result = dict(mode='minimum_sections_compact', has_solution=False, diagnostics=[])
        _restaff_previous(changed, previous, result, 10, 1, False)
        self.assertFalse(result['has_solution'])


class LoadRuleTests(unittest.TestCase):
    """Base load first, at most the extra limit, and extra hours shared evenly."""

    def _data(self, sections, spread=None):
        data = fixture((10,) * sections)
        data['rooms'] += [
            dict(id=f'R{i}', name_ar='قاعة', type='classroom', capacity=40, blackouts=[]) for i in (2, 3)
        ]
        data['solver_workers'] = 1
        data = _staffed(data, ['A', 'B', 'C'])
        for teacher in data['teachers']:  # every section is 120 minutes a week
            teacher.update(base_weekly_minutes=120, max_extra_minutes=240, max_weekly_minutes=360)
        if spread is not None:
            data['teacher_extra_spread_minutes'] = spread
        return data

    def _loads(self, result):
        loads = Counter()
        for assignment in result['assignments']:
            loads[assignment['teacher_id']] += 120
        return sorted(loads[t] for t in 'ABC')

    def test_no_extra_hours_while_someone_is_below_base(self):
        result = solve(self._data(2), seconds=10, plan_sections=False)
        self.assertTrue(result['has_solution'], result['diagnostics'])
        self.assertEqual(self._loads(result), [0, 120, 120])

    def test_extra_hours_only_after_every_base_load_is_full(self):
        result = solve(self._data(4), seconds=10, plan_sections=False)
        self.assertTrue(result['has_solution'], result['diagnostics'])
        self.assertEqual(self._loads(result), [120, 120, 240])

    def test_extra_hours_are_shared_evenly(self):
        # 360 extra minutes: 120 each, never 240 + 120 + 0 when the spread is one hour.
        result = solve(self._data(6, spread=60), seconds=10, plan_sections=False)
        self.assertTrue(result['has_solution'], result['diagnostics'])
        self.assertEqual(self._loads(result), [240, 240, 240])

    def test_switch_allows_extra_hours_while_others_are_below_base(self):
        # Only A can teach C_1 and C_2 (240 minutes, base 120); B and C share C_3,
        # so one of them stays below base while A teaches extra hours.
        data = self._data(3)
        for section in data['sections']:
            section['teacher_ids'] = ['A'] if section['id'] in ('C_1', 'C_2') else ['B', 'C']
        self.assertFalse(solve(data, seconds=10, plan_sections=False)['has_solution'])
        data['teacher_extra_after_base'] = False
        result = solve(data, seconds=10, plan_sections=False)
        self.assertTrue(result['has_solution'], result['diagnostics'])
        self.assertEqual(self._loads(result), [0, 120, 240])

    def test_with_extra_allowed_early_base_loads_are_still_preferred(self):
        data = self._data(4)
        data.update(teacher_extra_after_base=False, teacher_extra_shared_evenly=False)
        result = solve(data, seconds=10, plan_sections=False)
        self.assertTrue(result['has_solution'], result['diagnostics'])
        self.assertEqual(self._loads(result), [120, 120, 240])  # not 0 + 240 + 240
        self.assertGreater(result['validation']['metrics']['teacher_load_score'], 0)

    def test_even_sharing_can_be_switched_off(self):
        # Spread 0: B, C at base with no extra would block A's extra unless sharing is off.
        data = self._data(4, spread=0)
        for section in data['sections']:
            section['teacher_ids'] = (
                ['A'] if section['id'] in ('C_1', 'C_2') else (['B'] if section['id'] == 'C_3' else ['C'])
            )
        data['teacher_extra_after_base'] = False
        self.assertFalse(solve(data, seconds=10, plan_sections=False)['has_solution'])
        data['teacher_extra_shared_evenly'] = False
        result = solve(data, seconds=10, plan_sections=False)
        self.assertTrue(result['has_solution'], result['diagnostics'])
        self.assertEqual(self._loads(result), [120, 120, 240])

    def test_checker_rejects_uneven_or_early_extra_hours(self):
        data = self._data(4)
        result = solve(data, seconds=10, plan_sections=False)
        ctx = prepare(planned_data(data, result))
        assignments = copy.deepcopy(result['assignments'])
        for assignment in assignments:  # give A two sections and C none: C is below base
            if assignment['teacher_id'] == 'C':
                assignment['teacher_id'] = (
                    'B'
                    if any(x['teacher_id'] == 'A' and x['start'] == assignment['start'] for x in assignments)
                    else 'A'
                )
        report = inspect_solution(ctx, assignments)
        self.assertFalse(report['valid'])
        self.assertTrue(any('below base teaching load' in e for e in report['errors']), report['errors'])


if __name__ == '__main__':
    unittest.main()
