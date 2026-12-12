import csv
import json
import tempfile
import unittest
from pathlib import Path

from massar.adapters import inputs
from massar.config.settings import (
    apply_major_totals,
    apply_room_inventory,
    apply_student_counts,
    intake_counts,
    read_intakes,
    read_major_totals,
    read_rules,
)
from massar.core.errors import InputError
from massar_input.testing import copy_input, using_input, write_input

ROOT = Path(__file__).resolve().parents[1]
NAMES = {'SE':'هندسة البرمجيات', 'CS':'علم الحاسوب', 'AI':'علم البيانات والذكاء الاصطناعي',
         'CYBER':'الأمن السيبراني', 'CIS':'نظم المعلومات الحاسوبية'}


def _settings():
    """The rooms in massar_input/data/rooms.json, and each cohort's intake from the intake source."""
    rooms = inputs.room_inventory()
    return rooms, intake_counts(read_intakes(ROOT/'extra information/student_numbers/student_expected_number_for_each_semester.csv'), NAMES)


class SettingsTests(unittest.TestCase):
    def test_course_switches_cover_current_timetable_and_allow_disabling(self):
        catalog = inputs.curriculum()
        switches = inputs.course_switches()
        # Every college course of the plans, except those taught in other colleges.
        outside = set(inputs.external_settings()['courses'])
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

    def test_current_settings_preserve_source_counts_and_capacities(self):
        rooms, students = _settings()
        data = json.loads((ROOT/'data/massar_section_templates.json').read_text())
        before = json.dumps(data, sort_keys=True)
        adjusted = apply_room_inventory(data, rooms)
        self.assertEqual({r['id']: r['capacity'] for r in adjusted['rooms'] if r['id'] in rooms},
                         {rid: room['capacity'] for rid, room in rooms.items()})
        self.assertEqual(json.dumps(data, sort_keys=True), before)  # The input is not changed.
        source = read_intakes(ROOT/'extra information/student_numbers/student_expected_number_for_each_semester.csv')
        names = NAMES
        self.assertEqual(apply_student_counts(source, students, names), source)

    def test_edits_change_inputs_without_mutating_sources(self):
        rooms, students = _settings()
        data = json.loads((ROOT/'data/massar_section_templates.json').read_text())
        source = read_intakes(ROOT/'extra information/student_numbers/student_expected_number_for_each_semester.csv')
        names = NAMES
        rooms['T101']['capacity'] = 80
        students['2026', '1', 'SE'] = 170
        changed = apply_room_inventory(data, rooms)
        intakes = apply_student_counts(source, students, names)
        self.assertEqual(next(r['capacity'] for r in changed['rooms'] if r['id']=='T101'), 80)
        self.assertEqual(next(r['capacity'] for r in data['rooms'] if r['id']=='T101'), 73)
        self.assertEqual(next(r['عدد الطلبة الجدد'] for r in intakes
            if r['السنة المرجعية']=='2026' and r['الفصل']=='الأول' and r['نوع الصف']=='إجمالي الفصل'), '401')
        self.assertEqual(next(r['عدد الطلبة الجدد'] for r in source
            if r['السنة المرجعية']=='2026' and r['الفصل']=='الأول' and r['نوع الصف']=='إجمالي الفصل'), '400')

    def test_major_totals_change_intake_counts_used_for_demand(self):
        _, cohort_weights = _settings()
        names = NAMES
        totals = read_major_totals(ROOT/'settings', names)
        self.assertEqual(totals, {'SE':190, 'CS':188, 'AI':171, 'CYBER':150, 'CIS':192})
        adjusted = apply_major_totals(cohort_weights, totals)
        for major, expected in totals.items():
            self.assertEqual(sum(value for (year, semester, code), value in adjusted.items()
                                 if code == major and value is not None), expected)
        self.assertEqual(adjusted['2023','1','SE'], 48)
        self.assertIsNone(adjusted['2023','2','SE'])
        source = read_intakes(ROOT/'extra information/student_numbers/student_expected_number_for_each_semester.csv')
        intakes = apply_student_counts(source, adjusted, names)
        self.assertEqual(sum(int(row['عدد الطلبة الجدد']) for row in intakes
                             if row['نوع الصف']=='تخصص مستقل' and row['عدد الطلبة الجدد']!='غير محدد'), 891)
        changed = apply_major_totals(cohort_weights, dict(totals, SE=191))
        self.assertEqual(sum(value for (year, semester, code), value in changed.items()
                             if code == 'SE' and value is not None), 191)
        self.assertEqual(cohort_weights['2023','1','SE'], 169)

    def test_invalid_room_capacity_is_rejected(self):
        course = dict(code='0612102', name='Math', credit_hours=3)
        for capacity in ('zero', 0, 40.5):
            room = dict(room_id='T101', name='101', type='classroom', capacity=capacity)
            with self.subTest(capacity=capacity), tempfile.TemporaryDirectory() as directory:
                with using_input(write_input(directory, courses=[course], rooms=[room])):
                    with self.assertRaisesRegex(InputError, r'(?s)rooms\.json.*capacity'):
                        inputs.room_inventory()

    def test_rules_file_values_defaults_and_mistakes(self):
        rules = read_rules(ROOT/'settings')
        self.assertEqual((rules['current_year'], rules['current_semester']), (2026, 1))
        self.assertIs(rules['extra_hours_shared_evenly'], False)
        self.assertEqual(rules['minimum_section_fill_percent'], 50)
        self.assertEqual(rules['minimum_course_fill_percent'], 30)
        self.assertEqual(rules['registration_percent'], 80)
        self.assertIs(rules['sections_may_have_no_teacher'], True)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            self.assertEqual(read_rules(path)['time_limit_minutes'], 15)  # No file: defaults.
            (path/'rules.csv').write_text('setting,value\ntime_limit_minutes,0.5\n')
            self.assertEqual(read_rules(path), dict(time_limit_minutes=0.5, extra_hours_shared_evenly=True,
                                                    extra_only_after_every_base_load_is_full=True,
                                                    demand_source='forecast',
                                                    minimum_section_fill_percent=20,
                                                    minimum_course_fill_percent=0,
                                                    students_may_miss_courses=False,
                                                    sections_may_have_no_teacher=False,
                                                    registration_percent=100))
            for text, message in [('current_semester,3', 'current_semester must be 1 or 2'),
                                  ('extra_hours_shared_evenly,yes', 'must be 0 or 1'),
                                  ('demand_source,student', 'forecast or students'),
                                  ('minimum_section_fill_percent,0.5', 'whole number from 0 to 99'),
                                  ('minimum_course_fill_percent,100', 'whole number from 0 to 99'),
                                  ('registration_percent,0', 'whole number from 1 to 100'),
                                  ('time_limit_minutes,nan', 'positive number'),
                                  ('time_limt_minutes,5', 'unknown setting'),
                                  ('current_year,2026\ncurrent_year,2027', 'listed twice')]:
                with self.subTest(text=text):
                    (path/'rules.csv').write_text('setting,value\n' + text + '\n')
                    with self.assertRaisesRegex(InputError, message):
                        read_rules(path)
