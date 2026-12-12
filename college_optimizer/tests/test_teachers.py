"""Teacher settings, outside-IT courses, and teacher assignment on the large-scenario planner."""
import copy
from collections import Counter
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from massar.demand.teachers import with_teachers
from massar.scheduling.solver import solve
from massar.settings import course_labels, read_teachers
from massar.errors import InputError
from massar.validation import prepare
from massar.sections import planned_data
from massar.scheduling.checker import inspect_solution

from test_planning import fixture

ROOT = Path(__file__).resolve().parents[1]
CATALOG = {r['course_code'] for r in json.loads(
    (ROOT / 'course_requirements/five_majors_degree_plans.json').read_text())['records']}


HEADER = 'teacher_id,teacher_name,active,rank,base_weekly_hours,max_extra_hours,wants_extra_hours,historical_weekly_hours,courses\n'


def _settings(teachers):
    """Settings with one faculty course (Math) and one course taught outside IT (Calculus, in data/external.json)."""
    directory = Path(tempfile.mkdtemp())
    (directory / 'teachers.csv').write_text(HEADER + teachers)
    (directory / 'courses.csv').write_text('course_code,course_name,category,catalog_types,enabled,room\n'
                                         '0612102,Math,Faculty Requirements,كلية إجباري,1,both\n'
                                         '0302106,Calculus,Faculty Requirements,كلية إجباري,1,\n')
    return directory


class TeacherSettingsTests(unittest.TestCase):
    def test_courses_column_controls_which_teacher_can_be_assigned(self):
        directory = _settings('A,أ,1,دكتور,,,,0,\nB,ب,1,مدرس,,,,0,Math\n')
        data = fixture((10,))
        data['sections'][0]['course_code'] = '0612102'
        selected = with_teachers(data, read_teachers(directory, CATALOG))
        result = solve(selected, plan_sections=False, optimize=False)
        self.assertEqual(result['assignments'][0]['teacher_id'], 'B')
        (directory / 'teachers.csv').write_text(HEADER + 'A,أ,1,دكتور,,,,0,\nB,ب,1,مدرس,,,,0,\n')
        with self.assertRaisesRegex(InputError, '0612102: no active teacher selected'):
            with_teachers(data, read_teachers(directory, CATALOG))
        (directory / 'teachers.csv').write_text(HEADER + 'A,أ,1,دكتور,,,,0,Calculus\n')
        with self.assertRaisesRegex(InputError, 'external'):
            read_teachers(directory, CATALOG)

    def test_course_labels_tag_field_training_and_join_one_course_with_two_codes(self):
        hpc = 'الحوسبة عالية الأداء والبيانات الضخمة'
        labels = course_labels({'0612390': 'التدريب الميداني', '0616390': 'التدريب الميداني',
                                '0615334': hpc, '0615434': hpc, '0612102': 'Math'})
        self.assertEqual(labels, {'التدريب الميداني - CS': ['0612390'], 'التدريب الميداني - CYBER': ['0616390'],
                                  hpc: ['0615334', '0615434'], 'Math': ['0612102']})
        with self.assertRaisesRegex(InputError, 'share the name'):
            course_labels({'0612102': 'Math', '0612103': 'Math'})

    def test_project_settings_list_the_real_active_teachers(self):
        staff = read_teachers(ROOT / 'settings', CATALOG)
        names = {t['name_ar'] for t in staff['teachers']}
        self.assertEqual(len(staff['teachers']), 23)
        self.assertNotIn('هـ . ت', names)
        self.assertTrue(all(ids for ids in staff['qualifications'].values()))
        self.assertEqual(staff['qualifications']['0615334'], ['T03'])
        self.assertEqual(staff['qualifications']['0615434'], ['T03'])

    def test_field_training_without_its_major_is_rejected_with_the_choices(self):
        directory = Path(tempfile.mkdtemp())
        shutil.copytree(ROOT / 'settings', directory, dirs_exist_ok=True)
        path = directory / 'teachers.csv'
        path.write_text(path.read_text(encoding='utf-8-sig').replace('التدريب الميداني - CS', 'التدريب الميداني'))
        with self.assertRaisesRegex(InputError, 'T02 .*Write one of: التدريب الميداني - CS'):
            read_teachers(directory, CATALOG)

    def test_inactive_teachers_and_limits(self):
        staff = read_teachers(_settings('A,أ,1,دكتور,,0,,0,Math\nB,ب,0,مدرس,,,,0,Math\n'), CATALOG)
        self.assertEqual([t['id'] for t in staff['teachers']], ['A'])
        self.assertEqual(staff['teachers'][0]['max_weekly_minutes'], 720)  # doctor: 12 h base, no extra
        self.assertEqual(staff['qualifications'], {'0612102': ['A']})

    def test_teachers_who_do_not_want_extra_hours_teach_their_base_only(self):
        staff = read_teachers(_settings('A,أ,1,مدرس,,6,1,0,Math\nB,ب,1,مدرس,,6,0,0,Math\nC,ج,1,مدرس,,6,,0,Math\n'),
                              CATALOG)
        limits = {t['id']: (t['max_extra_minutes'], t['max_weekly_minutes']) for t in staff['teachers']}
        self.assertEqual(limits, {'A': (360, 1260), 'B': (0, 900), 'C': (360, 1260)})  # blank = 1

    def test_invalid_rows_are_rejected(self):
        for teachers in ['A,أ,2,مدرس,,,,0,\n', 'A,أ,1,مدرس,abc,,,0,\n', 'A,أ,1,بروف,,,,0,\n',
                         'A,أ,1,مدرس,,,2,0,\n',
                         'A,أ,1,مدرس,,,,0,Unknown course\n', 'A,أ,1,مدرس,,,,0,Math; Math\n']:
            with self.subTest(teachers=teachers), self.assertRaises(InputError):
                read_teachers(_settings(teachers), CATALOG)

    def test_missing_teacher_file_means_teachers_off(self):
        self.assertIsNone(read_teachers(Path(tempfile.mkdtemp()), CATALOG))


def _staffed(data, teachers, qualifications=None):
    staff = dict(teachers=[dict(id=t, name_ar=t, blackouts=[], max_weekly_minutes=None) for t in teachers],
                 qualifications=qualifications or {}, source='test')
    return with_teachers(data, staff)


class TeacherAssignmentTests(unittest.TestCase):
    def test_courses_without_qualifications_are_open_to_any_teacher_and_outside_courses_need_none(self):
        data = fixture((20,))
        data['sections'].append(dict(copy.deepcopy(data['sections'][0]), id='E_1', course_code='E',
                                     teaching_location='outside_it'))
        staffed = _staffed(data, ['A', 'B'], {'C': ['B']})
        sections = {s['id']: s for s in staffed['sections']}
        self.assertEqual(sections['C_1']['teacher_ids'], ['B'])
        self.assertEqual(sections['E_1']['teacher_ids'], [])
        self.assertFalse(sections['E_1']['teacher_required'])
        data['sections'][0]['course_code'] = 'X'
        self.assertEqual(_staffed(data, ['A', 'B'], {'C': ['B']})['teacher_assignment']['courses_any_teacher'], ['X'])

    def _large(self):
        data = fixture((240,), capacity=100)
        data['groups'] = [dict(id=f'G{i}', students=60, section_ids=['C_1'], splittable=True) for i in range(4)]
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
        data['rooms'] += [dict(id=f'R{i}', name_ar='قاعة', type='classroom', capacity=100, blackouts=[]) for i in (2, 3)]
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
        from massar.scheduling.planning import solve_sections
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
        from massar.scheduling.planning import _restaff_previous
        data = self._large()
        previous = solve(data, seconds=10)  # A plan made before teachers were set.
        self.assertTrue(previous['has_solution'], previous['diagnostics'])
        staffed = _staffed(data, ['A', 'B', 'C'])
        result = dict(mode='minimum_sections_compact', has_solution=False, diagnostics=[],
                      required_sections_lower_bound=3)
        _restaff_previous(staffed, previous, result, 10, 1, False)
        self.assertTrue(result['has_solution'], result['diagnostics'])
        self.assertTrue(result['validation']['valid'])
        self.assertTrue(all(a['teacher_id'] in 'ABC' for a in result['assignments']))
        # Different student numbers: the previous sections no longer fit and are not used.
        changed = _staffed(dict(data, groups=[dict(g, students=50) for g in data['groups']],
                                sections=[dict(s, students=200) for s in data['sections']]), ['A', 'B', 'C'])
        result = dict(mode='minimum_sections_compact', has_solution=False, diagnostics=[])
        _restaff_previous(changed, previous, result, 10, 1, False)
        self.assertFalse(result['has_solution'])


class LoadRuleTests(unittest.TestCase):
    """Base load first, at most the extra limit, and extra hours shared evenly."""

    def _data(self, sections, spread=None):
        data = fixture((10,) * sections)
        data['rooms'] += [dict(id=f'R{i}', name_ar='قاعة', type='classroom', capacity=40, blackouts=[]) for i in (2, 3)]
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
            section['teacher_ids'] = ['A'] if section['id'] in ('C_1', 'C_2') else (
                ['B'] if section['id'] == 'C_3' else ['C'])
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
        a_slots = []
        for assignment in assignments:  # give A two sections and C none: C is below base
            if assignment['teacher_id'] == 'C':
                assignment['teacher_id'] = 'B' if any(x['teacher_id'] == 'A' and x['start'] == assignment['start']
                                                      for x in assignments) else 'A'
        report = inspect_solution(ctx, assignments)
        self.assertFalse(report['valid'])
        self.assertTrue(any('below base teaching load' in e for e in report['errors']), report['errors'])


if __name__ == '__main__':
    unittest.main()
