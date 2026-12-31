"""timetable.json says the same as the CSVs, with IDs and day numbers in place of names."""

import csv
import json
import unittest
from pathlib import Path

from college_optimizer.adapters.reports.timetable import table_rows, timetable_json
from college_optimizer.core.shared.sections import with_result_supervision

# The reference run: its input, its result and the CSV it wrote.
RUN = Path(__file__).resolve().parents[1] / 'extra information/college_output'
DAYS = ['أحد', 'إثنين', 'ثلاثاء', 'أربعاء', 'خميس', 'جمعة', 'سبت']


class TimetableJson(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        data = json.loads((RUN / 'input_snapshot.json').read_text(encoding='utf-8'))
        result = json.loads((RUN / 'result.json').read_text(encoding='utf-8'))
        data = with_result_supervision(data, result)
        cls.teachers = {t['id']: t['name_ar'] for t in data['teachers']}
        cls.rooms = {r['id']: r['name_ar'] for r in data['rooms']}
        cls.not_offered = result['courses_not_offered']
        cls.exported = timetable_json(table_rows(data, result, include_ids=True), cls.not_offered)
        with (RUN / 'timetable.csv').open(encoding='utf-8-sig', newline='') as stream:
            cls.rows = list(csv.DictReader(stream))

    def test_every_section_matches_its_csv_row(self):
        self.assertEqual(len(self.exported['sections']), len(self.rows))
        for section, row in zip(self.exported['sections'], self.rows, strict=True):
            with self.subTest(course=section['course_code'], section=section['section_number']):
                self.assertEqual(section['course_code'], row['رقم المادة'])
                self.assertEqual(str(section['section_number']), row['الشعبة'])
                self.assertEqual(self.teachers.get(section['teacher_id'], 'غير مسند'), row['المدرس'])
                self.assertEqual(str(section['students']), row['عدد الطلبة'])
                self.assertEqual('،'.join(DAYS[d] for d in section['days']) or '—', row['الأيام'])
                self.assertEqual((section['start'] or '—', section['end'] or '—'), (row['من'], row['إلى']))
                if section['room_id']:
                    self.assertEqual(self.rooms[section['room_id']], row['القاعة'])
                else:
                    self.assertIn(row['القاعة'], ('Online', 'لا يتطلب قاعة'))
                limit = row['الحد الأقصى للطلبة']
                self.assertEqual(section['max_students'], int(limit) if limit.isdigit() else None)

    def test_courses_not_offered_keep_everything_but_the_name(self):
        self.assertEqual(
            self.exported['courses_not_offered'],
            [
                {
                    'course_code': row['رقم المادة'],
                    'students': None if row['عدد الطلبة'] == '' else row['عدد الطلبة'],
                    'reason': row['السبب'],
                    'type': row['الفئة'],
                }
                for row in self.not_offered
            ],
        )


if __name__ == '__main__':
    unittest.main()
