import csv
import json
import tempfile
import unittest
from pathlib import Path

from college_optimizer.adapters import inputs
from college_optimizer.core.shared.errors import InputError
from college_optimizer.core.shared.rooms import apply_room_inventory
from massar_input import load_input
from massar_input.testing import copy_input, using_input, write_input

ROOT = Path(__file__).resolve().parents[1]
NAMES = {'SE':'هندسة البرمجيات', 'CS':'علم الحاسوب', 'AI':'علم البيانات والذكاء الاصطناعي',
         'CYBER':'الأمن السيبراني', 'CIS':'نظم المعلومات الحاسوبية'}


class SettingsTests(unittest.TestCase):
    def test_course_switches_cover_current_timetable_and_allow_disabling(self):
        catalog = inputs.curriculum()
        switches = inputs.course_switches()
        # Every college course of the plans, except those taught in other colleges.
        outside = {course.code for course in load_input().courses if course.outside_department}
        self.assertEqual(set(switches), {record['course_code'] for record in catalog['records']
                                         if record['category'] in ('كلية إجباري', 'تخصص إجباري', 'تخصص اختياري')}
                         - outside)
        self.assertNotIn('0202100', switches)
        with (ROOT/'extra information/university_schedule/real_university_schedule.tsv').open(
                encoding='utf-8-sig', newline='') as stream:
            real_codes = {row['رقم المادة'] for row in csv.DictReader(stream, delimiter='\t')}
        electives = {r['course_code'] for r in catalog['records'] if r['category'] == 'تخصص اختياري'}
        self.assertTrue(all(not on for code, on in switches.items() if code in electives - real_codes))
        self.assertTrue(switches['0612112'])

        def switch_off(name, items):
            if name == 'courses.json':
                return [dict(c, offered=False) if c['code'] == '0612112' else c for c in items]
            return None

        with tempfile.TemporaryDirectory() as directory, using_input(copy_input(directory, switch_off)):
            self.assertFalse(inputs.course_switches()['0612112'])

    def test_room_inventory_sets_capacities_without_mutating_the_input(self):
        rooms = inputs.room_inventory()
        data = json.loads((ROOT/'data/massar_section_templates.json').read_text())
        before = json.dumps(data, sort_keys=True)
        adjusted = apply_room_inventory(data, rooms)
        self.assertEqual({r['id']: r['capacity'] for r in adjusted['rooms'] if r['id'] in rooms},
                         {rid: room['capacity'] for rid, room in rooms.items()})
        self.assertEqual(json.dumps(data, sort_keys=True), before)  # The input is not changed.
        rooms['T101']['capacity'] = 80
        changed = apply_room_inventory(data, rooms)
        self.assertEqual(next(r['capacity'] for r in changed['rooms'] if r['id']=='T101'), 80)
        self.assertEqual(next(r['capacity'] for r in data['rooms'] if r['id']=='T101'), 73)

    def test_invalid_room_capacity_is_rejected(self):
        course = dict(code='0612102', name='Math', credit_hours=3)
        for capacity in ('zero', 0, 40.5):
            room = dict(room_id='T101', name='101', type='classroom', capacity=capacity)
            with self.subTest(capacity=capacity), tempfile.TemporaryDirectory() as directory:
                with using_input(write_input(directory, courses=[course], rooms=[room])):
                    with self.assertRaisesRegex(InputError, r'(?s)rooms\.json.*capacity'):
                        inputs.room_inventory()

    def test_rules_values_defaults_and_mistakes(self):
        rules = inputs.rules()
        self.assertEqual((rules['current_year'], rules['current_semester']), (2026, 1))
        self.assertIs(rules['extra_hours_shared_evenly'], False)
        self.assertEqual(rules['minimum_section_fill_percent'], 50)
        self.assertEqual(rules['minimum_course_fill_percent'], 30)
        self.assertEqual(rules['registration_percent'], 80)
        self.assertIs(rules['sections_may_have_no_teacher'], True)
        course = dict(code='0612102', name='Math', credit_hours=3)
        with tempfile.TemporaryDirectory() as directory:
            # Only the term and the time limit given: every other rule takes its default.
            with using_input(write_input(directory, courses=[course], rules=dict(time_limit_minutes=0.5))):
                self.assertEqual(inputs.rules(), dict(time_limit_minutes=0.5, current_year=2026, current_semester=1,
                                                      extra_only_after_every_base_load_is_full=True,
                                                      extra_hours_shared_evenly=True,
                                                      demand_source='forecast',
                                                      minimum_section_fill_percent=20,
                                                      minimum_course_fill_percent=0,
                                                      students_may_miss_courses=False,
                                                      sections_may_have_no_teacher=False,
                                                      registration_percent=100))
            for wrong, field in [(dict(current_semester=3), 'current_semester'),
                                 (dict(current_year=None), 'current_year'),
                                 (dict(extra_hours_shared_evenly='yes'), 'extra_hours_shared_evenly'),
                                 (dict(extra_hours_shared_evenly=1), 'extra_hours_shared_evenly'),
                                 (dict(demand_source='student'), 'demand_source'),
                                 (dict(minimum_section_fill_percent=0.5), 'minimum_section_fill_percent'),
                                 (dict(minimum_course_fill_percent=100), 'minimum_course_fill_percent'),
                                 (dict(registration_percent=0), 'registration_percent'),
                                 (dict(time_limit_minutes=float('nan')), 'time_limit_minutes'),
                                 (dict(time_limit_minutes=-1), 'time_limit_minutes'),
                                 (dict(time_limt_minutes=5), 'time_limt_minutes')]:
                with self.subTest(wrong=wrong), using_input(write_input(directory, courses=[course], rules=wrong)):
                    with self.assertRaisesRegex(InputError, rf'(?s)rules\.json.*{field}'):
                        inputs.rules()


class ElectiveHoursTests(unittest.TestCase):
    """The elective hours come from massar_input/data/programs.json; the forecast needs one value."""

    def test_read_from_programs(self):
        self.assertEqual(inputs.elective_credits(), dict(major_elective_credits=9, university_elective_credits=9))

    def test_programs_must_agree_for_the_forecast(self):
        def edit(name, items):
            if name == 'programs.json':
                items[0]['university_elective_credits'] = 6
            return items

        with tempfile.TemporaryDirectory() as folder, using_input(copy_input(folder, edit)), \
                self.assertRaisesRegex(InputError, 'same major_elective_credits'):
            inputs.elective_credits()
