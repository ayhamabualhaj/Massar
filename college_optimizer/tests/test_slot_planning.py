import copy
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from ortools.sat.python import cp_model
from test_planning import fixture

from college_optimizer.adapters.reports.timetable import table_rows
from college_optimizer.core.shared.budget import run_budget
from college_optimizer.core.shared.errors import InputError
from college_optimizer.core.shared.scheduling.checker import (
    check_enrollments,
    check_saved_timetable,
    inspect_solution,
)
from college_optimizer.core.shared.scheduling.planning import assign_teachers, solve_sections
from college_optimizer.core.shared.scheduling.slot_planning import solve_slot_sections
from college_optimizer.core.shared.sections import planned_data
from college_optimizer.core.shared.validation import prepare


def setUpModule():
    # These tests check where runs go by default, so the developer's own setting must not apply.
    os.environ.pop('MASSAR_STATE_DIR', None)


class CompactSlotTests(unittest.TestCase):
    def test_late_first_plan_can_use_staffing_reserve_then_assign_teachers(self):
        data = fixture((240,), capacity=120)
        data.update(teachers_enabled=True, teachers=[dict(id='A')], solver_workers=1)
        data['sections'][0]['teacher_ids'] = ['A']
        data['groups'] = [dict(id='students', students=240, section_ids=['C_1'], splittable=True)]
        native_solve = cp_model.CpSolver.solve
        start = time.monotonic()
        section_searches = []

        def find_plan(solver, model, callback=None):
            if callback is None:
                return native_solve(solver, model)
            section_searches.append(callback)
            self.assertAlmostEqual(solver.parameters.max_time_in_seconds, 300, delta=2)
            self.assertAlmostEqual(callback.handoff_at - start, 180, delta=2)
            # Advance only the handoff clock. The live CP-SAT search must still
            # accept its first feasible plan after the three-minute mark.
            with patch('college_optimizer.core.shared.scheduling.memory.time') as clock:
                clock.monotonic.return_value = callback.handoff_at + 1
                self.assertFalse(callback.is_due())
                status = native_solve(solver, model, callback)
                self.assertTrue(callback.is_due())
                return status

        with run_budget(300), patch.object(cp_model.CpSolver, 'solve', find_plan):
            result = solve_sections(data, seconds=300, optimize=False)
        self.assertEqual(len(section_searches), 1)
        self.assertTrue(result['has_solution'], result['diagnostics'])
        self.assertTrue(result['validation']['valid'])
        self.assertTrue(all(a['teacher_id'] == 'A' for a in result['assignments']))

    def test_section_plan_at_deadline_still_requires_valid_staffing(self):
        data = fixture((10,))
        data['groups'] = [dict(id='G', students=10, section_ids=['C_1'], splittable=True)]
        plan = solve_slot_sections(data, seconds=2)
        self.assertTrue(plan['has_solution'])
        effective = planned_data(data, plan)
        effective.update(teachers_enabled=True, teachers=[dict(id='A')])
        effective['sections'][0]['teacher_ids'] = ['A']
        with patch('college_optimizer.core.shared.scheduling.fixed.solve_fixed') as staff_search:
            assign_teachers(plan, effective, seconds=0)
            staff_search.assert_not_called()
        self.assertFalse(plan['has_solution'])
        self.assertEqual(plan['status'], 'UNKNOWN')

    def data(self):
        data = fixture((60,), capacity=30)
        data['groups'] = [
            dict(id=f'G{i}', students=20, section_ids=['C_1'], splittable=True) for i in range(3)
        ]
        return data

    def check(self, data, sections):
        before = copy.deepcopy(data)
        result = solve_slot_sections(data, seconds=5)
        self.assertTrue(result['has_solution'], result['diagnostics'])
        self.assertEqual(result['section_plan']['opened_sections'], sections)
        effective = planned_data(data, result)
        ctx = prepare(effective)
        check_enrollments(prepare(data), ctx)
        self.assertTrue(inspect_solution(ctx, result['assignments'])['valid'])
        self.assertEqual(data, before)
        return result, effective

    def test_split_batches_fit_two_sections_and_export_actual_times(self):
        data = self.data()
        result, effective = self.check(data, 2)
        self.assertEqual(sum(g['students'] for g in effective['groups']), 60)
        self.assertTrue(result['section_plan']['minimum_proven'])
        rows = table_rows(data, result)
        self.assertEqual(sum(r['عدد الطلبة'] for r in rows), 60)
        self.assertTrue(all(r['من'] != '—' and r['القاعة'] != '—' for r in rows))

    def test_multicourse_students_keep_complete_clash_free_schedules(self):
        data = self.data()
        data['rooms'].append(dict(data['rooms'][0], id='R2'))
        data['sections'].append(dict(data['sections'][0], id='D', course_code='D'))
        for group in data['groups']:
            group['section_ids'].append('D')
        _, effective = self.check(data, 4)
        self.assertTrue(all(len(g['section_ids']) == 2 for g in effective['groups']))
        bad = copy.deepcopy(effective)
        bad['groups'][0]['section_ids'].pop()
        with self.assertRaises(InputError):
            check_enrollments(prepare(data), prepare(bad))

    def clashing_courses(self, starts):
        """One group needs courses C and D; with one start time they can only clash."""
        data = fixture((10,), capacity=40)
        data['patterns']['P']['starts'] = starts
        data['rooms'].append(dict(data['rooms'][0], id='R2'))
        data['sections'].append(dict(data['sections'][0], id='D', course_code='D'))
        data['groups'] = [dict(id='G', students=10, section_ids=['C_1', 'D'], splittable=True)]
        return data

    def test_a_course_that_cannot_fit_is_missed_only_when_allowed(self):
        strict = solve_slot_sections(self.clashing_courses([510]), seconds=3)
        self.assertFalse(strict['has_solution'])
        data = dict(self.clashing_courses([510]), students_may_miss_courses=True)
        result = solve_slot_sections(data, seconds=3)
        self.assertTrue(result['has_solution'], result['diagnostics'])
        [missed] = result['missed_courses']
        self.assertEqual(missed['students'], 10)
        self.assertIn(missed['course_code'], ('C', 'D'))
        effective = planned_data(data, result)
        self.assertEqual(len(effective['sections']), 1)
        self.assertTrue(inspect_solution(prepare(effective), result['assignments'])['valid'])
        self.assertTrue(check_saved_timetable(data, result)['valid'])
        self.assertTrue(any('did not fit without a clash' in d for d in result['diagnostics']))
        # A missed course must be recorded: dropping it silently still fails the check.
        with self.assertRaises(InputError):
            check_saved_timetable(data, dict(result, missed_courses=[]))

    def test_a_timetable_with_missed_courses_seeds_the_next_search(self):
        data = dict(self.clashing_courses([510]), students_may_miss_courses=True)
        first = solve_slot_sections(data, seconds=3)
        self.assertTrue(first['missed_courses'])
        again = solve_slot_sections(data, seconds=3, hints=first)
        self.assertTrue(again['has_solution'], again['diagnostics'])
        self.assertIs(again['search_statistics']['incumbent_hint_applied'], True)

    def test_courses_that_share_students_are_kept_apart_when_asked(self):
        data = self.clashing_courses([510, 570])
        # C and D are requested separately, so no group forbids them to meet at once.
        data['groups'] = [
            dict(id='GC', students=10, section_ids=['C_1'], splittable=True),
            dict(id='GD', students=10, section_ids=['D'], splittable=True),
        ]
        data['course_clash_weights'] = [dict(course_codes=['C', 'D'], students=10)]
        result = solve_slot_sections(data, seconds=5)
        self.assertTrue(result['has_solution'], result['diagnostics'])
        starts = {a['start'] for a in result['assignments']}
        self.assertEqual(starts, {510, 570})
        self.assertTrue(check_saved_timetable(data, result)['valid'])

    def test_nothing_is_missed_when_every_course_fits(self):
        data = dict(self.clashing_courses([510, 570]), students_may_miss_courses=True)
        result = solve_slot_sections(data, seconds=3)
        self.assertTrue(result['has_solution'], result['diagnostics'])
        self.assertEqual(result['missed_courses'], [])
        self.assertEqual(len(planned_data(data, result)['sections']), 2)

    def one_teacher_two_rooms(self):
        """40 students, 20-seat rooms and one start time: two sections meet at once, one teacher."""
        data = fixture((40,), capacity=20)
        data['patterns']['P']['starts'] = [510]
        data['rooms'].append(dict(data['rooms'][0], id='R2'))
        data['groups'] = [dict(id='G', students=40, section_ids=['C_1'], splittable=True)]
        data['teachers'] = [dict(id='A')]
        data['sections'][0]['teacher_ids'] = ['A']
        return data

    def test_teacher_limits_are_soft_only_when_sections_may_have_no_teacher(self):
        strict = solve_slot_sections(self.one_teacher_two_rooms(), seconds=3)
        self.assertFalse(strict['has_solution'])
        data = dict(self.one_teacher_two_rooms(), sections_may_have_no_teacher=True)
        result = solve_slot_sections(data, seconds=10)
        self.assertTrue(result['has_solution'], result['diagnostics'])
        self.assertEqual(len(planned_data(data, result)['sections']), 2)
        # The first plan (without teacher rules) seeded the full search.
        self.assertGreater(result['search_statistics']['first_plan_variables_hinted'], 0)

    def test_course_time_can_share_students_across_multiple_rooms(self):
        data = fixture((40,), capacity=20)
        data['patterns']['P']['starts'] = [510]
        data['rooms'].append(dict(data['rooms'][0], id='R2'))
        data['groups'] = [dict(id='G', students=40, section_ids=['C_1'], splittable=True)]
        result, effective = self.check(data, 2)
        self.assertEqual({a['start'] for a in result['assignments']}, {510})
        self.assertEqual(sorted(s['students'] for s in effective['sections']), [20, 20])

    def test_alternative_patterns_respect_blackouts(self):
        data = self.data()
        data['patterns']['Q'] = dict(days=[1, 3], duration=60, starts=[510, 570, 630])
        data['section_pattern_options'] = {'C_1': ['P', 'Q']}
        data['rooms'][0]['blackouts'] = [dict(day=0, start=0, end=1440)]
        _, effective = self.check(data, 2)
        self.assertTrue(all(s['pattern_id'] == 'Q' for s in effective['sections']))

    def test_online_delivery_needs_no_physical_room(self):
        data = self.data()
        data['rooms'] = []
        data['sections'][0].update(delivery='online', room_requirement='online')
        result, _ = self.check(data, 1)
        self.assertIsNone(result['assignments'][0]['room_id'])

    def test_restricted_search_failure_does_not_claim_global_infeasibility(self):
        data = self.data()
        data['patterns']['P']['starts'] = [510]
        data['rooms'].extend([dict(data['rooms'][0], id=f'R{i}') for i in (2, 3, 4)])
        data['sections'].append(dict(data['sections'][0], id='D', course_code='D'))
        for group in data['groups']:
            group['section_ids'].append('D')
        result = solve_slot_sections(data, seconds=3, route_limit=1)
        self.assertFalse(result['has_solution'])
        self.assertEqual(result['status'], 'UNKNOWN')
        self.assertEqual(result['assignments'], [])

    def test_memory_guard_also_works_before_compact_search_starts(self):
        data = dict(self.data(), solver_memory_limit_mb=256)
        with patch('college_optimizer.core.shared.scheduling.memory.memory_mb', return_value=300):
            result = solve_slot_sections(data, seconds=2)
        self.assertEqual(result['status'], 'UNKNOWN')
        self.assertTrue(result['search_statistics']['stopped_for_memory'])

    def test_checked_incumbent_hints_expanded_routes_without_adding_sections(self):
        data = self.data()
        first = solve_slot_sections(data, seconds=3, route_limit=1)
        self.assertTrue(first['has_solution'])
        improved = solve_slot_sections(data, seconds=3, route_limit=2, hints=first)
        self.assertTrue(improved['has_solution'])
        self.assertTrue(improved['search_statistics']['incumbent_hint_applied'])
        self.assertLessEqual(
            improved['section_plan']['opened_sections'], first['section_plan']['opened_sections']
        )
        self.assertTrue(
            inspect_solution(prepare(planned_data(data, improved)), improved['assignments'])['valid']
        )

    def test_valid_incumbent_survives_a_search_memory_stop(self):
        data = self.data()
        first = solve_slot_sections(data, seconds=3, route_limit=1)
        with patch('college_optimizer.core.shared.scheduling.memory.memory_mb', return_value=300):
            retained = solve_slot_sections(
                dict(data, solver_memory_limit_mb=256), seconds=2, route_limit=1, hints=first
            )
        self.assertTrue(retained['has_solution'])
        self.assertTrue(retained['search_statistics']['incumbent_retained'])
        self.assertTrue(retained['search_statistics']['stopped_for_memory'])
        self.assertEqual(retained['assignments'], first['assignments'])

    def test_changed_enrollment_cannot_reuse_an_old_incumbent(self):
        data = self.data()
        first = solve_slot_sections(data, seconds=3, route_limit=1)
        data['groups'][0]['students'] += 1
        data['sections'][0]['students'] += 1
        with patch('college_optimizer.core.shared.scheduling.memory.memory_mb', return_value=300):
            result = solve_slot_sections(
                dict(data, solver_memory_limit_mb=256), seconds=2, route_limit=1, hints=first
            )
        self.assertFalse(result['has_solution'])
        self.assertFalse(result['search_statistics']['incumbent_hint_applied'])

    def test_invalid_room_assignment_cannot_seed_or_bound_search(self):
        data = self.data()
        first = solve_slot_sections(data, seconds=3, route_limit=1)
        first['assignments'][0]['room_id'] = 'MISSING'
        with patch('college_optimizer.core.shared.scheduling.memory.memory_mb', return_value=300):
            result = solve_slot_sections(
                dict(data, solver_memory_limit_mb=256), seconds=2, route_limit=1, hints=first
            )
        self.assertFalse(result['has_solution'])
        self.assertFalse(result['search_statistics']['incumbent_hint_applied'])

    def test_main_replays_matching_incumbent_on_a_followup_run(self):
        data = fixture((240,), capacity=120)
        data['groups'] = [
            dict(id=f'G{i}', students=60, section_ids=['C_1'], splittable=True) for i in range(4)
        ]
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            source = directory / 'input.json'
            source.write_text(json.dumps(data))
            command = [
                sys.executable,
                '-B',
                str(Path(__file__).resolve().parents[2] / 'scripts/college/college_timetable.py'),
                '--input',
                str(source),
                '--output',
                str(directory / 'out'),
                '--routes',
                '1',
                '--workers',
                '1',
            ]
            first = subprocess.run([*command, '--seconds', '3'], check=False, capture_output=True, text=True)
            self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
            original = json.loads((directory / 'extra information/out/result.json').read_text())
            self.assertTrue(original['has_solution'])
            second = subprocess.run(
                [*command, '--seconds', '3', '--reuse-exact'], check=False, capture_output=True, text=True
            )
            self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
            resumed = json.loads((directory / 'extra information/out/result.json').read_text())
            self.assertTrue(resumed['has_solution'])
            self.assertEqual(resumed['reused_run'], original['run_metadata']['generated_at'])
            self.assertEqual(resumed['assignments'], original['assignments'])
            self.assertEqual(
                sorted(p.name for p in (directory / 'out').iterdir()), ['timetable.csv', 'timetable.json']
            )
            self.assertTrue((directory / 'extra information/out/by_major').is_dir())

    def test_large_room_cover_allows_extra_sections_when_large_room_is_closed(self):
        data = fixture((94,), capacity=80)
        data['rooms'].append(dict(data['rooms'][0], id='SMALL2'))
        data['rooms'].append(
            dict(
                data['rooms'][0],
                id='BIG',
                capacity=100,
                blackouts=[dict(day=day, start=0, end=1440) for day in (0, 2)],
            )
        )
        data['groups'] = [dict(id='G', students=94, section_ids=['C_1'], splittable=True)]
        result = solve_slot_sections(data, seconds=3, route_limit=2)
        self.assertTrue(result['has_solution'], result['diagnostics'])
        self.assertEqual(result['section_plan']['opened_sections'], 2)
        self.assertFalse(any(a['room_id'] == 'BIG' for a in result['assignments']))
        self.assertTrue(inspect_solution(prepare(planned_data(data, result)), result['assignments'])['valid'])

    def test_explicit_intact_groups_require_the_other_backend(self):
        data = self.data()
        data['groups'][0]['splittable'] = False
        with self.assertRaises(InputError):
            solve_slot_sections(data, seconds=1)


if __name__ == '__main__':
    unittest.main()
