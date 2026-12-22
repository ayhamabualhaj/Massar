"""Students per major spread over the intake cohorts."""

import tempfile
import unittest
from pathlib import Path

from college_optimizer.adapters import inputs
from college_optimizer.adapters.forecast import read_intakes
from college_optimizer.core.forecast.intakes import apply_major_totals, apply_student_counts, intake_counts
from college_optimizer.core.shared.errors import InputError
from massar_data.testing import copy_input, using_input

ROOT = Path(__file__).resolve().parents[2]
NAMES = {
    'SE': 'هندسة البرمجيات',
    'CS': 'علم الحاسوب',
    'AI': 'علم البيانات والذكاء الاصطناعي',
    'CYBER': 'الأمن السيبراني',
    'CIS': 'نظم المعلومات الحاسوبية',
}


def _intake_weights():
    """Each cohort's intake from data/forecast/intakes.csv."""
    return intake_counts(read_intakes(ROOT / 'data/forecast/intakes.csv'), NAMES)


class IntakeTests(unittest.TestCase):
    def test_current_major_totals_reproduce_the_intake_table(self):
        students = _intake_weights()
        source = read_intakes(ROOT / 'data/forecast/intakes.csv')
        self.assertEqual(apply_student_counts(source, students, NAMES), source)

    def test_edits_change_intake_counts_without_mutating_the_source(self):
        students = _intake_weights()
        source = read_intakes(ROOT / 'data/forecast/intakes.csv')
        students['2026', '1', 'SE'] = 170
        intakes = apply_student_counts(source, students, NAMES)
        self.assertEqual(
            next(
                r['عدد الطلبة الجدد']
                for r in intakes
                if r['السنة المرجعية'] == '2026' and r['الفصل'] == 'الأول' and r['نوع الصف'] == 'إجمالي الفصل'
            ),
            '401',
        )
        self.assertEqual(
            next(
                r['عدد الطلبة الجدد']
                for r in source
                if r['السنة المرجعية'] == '2026' and r['الفصل'] == 'الأول' and r['نوع الصف'] == 'إجمالي الفصل'
            ),
            '400',
        )

    def test_major_totals_change_intake_counts_used_for_demand(self):
        cohort_weights = _intake_weights()
        names = NAMES
        totals = inputs.major_totals()
        self.assertEqual(totals, {'SE': 190, 'CS': 188, 'AI': 171, 'CYBER': 150, 'CIS': 192})
        adjusted = apply_major_totals(cohort_weights, totals)
        for major, expected in totals.items():
            self.assertEqual(
                sum(
                    value
                    for (year, semester, code), value in adjusted.items()
                    if code == major and value is not None
                ),
                expected,
            )
        self.assertEqual(adjusted['2023', '1', 'SE'], 48)
        self.assertIsNone(adjusted['2023', '2', 'SE'])
        source = read_intakes(ROOT / 'data/forecast/intakes.csv')
        intakes = apply_student_counts(source, adjusted, names)
        self.assertEqual(
            sum(
                int(row['عدد الطلبة الجدد'])
                for row in intakes
                if row['نوع الصف'] == 'تخصص مستقل' and row['عدد الطلبة الجدد'] != 'غير محدد'
            ),
            891,
        )
        changed = apply_major_totals(cohort_weights, dict(totals, SE=191))
        self.assertEqual(
            sum(
                value
                for (year, semester, code), value in changed.items()
                if code == 'SE' and value is not None
            ),
            191,
        )
        self.assertEqual(cohort_weights['2023', '1', 'SE'], 169)

    def test_major_students_must_cover_every_program_once(self):
        def with_majors(rows):
            def edit(name, body):
                return rows if name == 'major_students.json' else None

            return edit

        for rows, message in [
            ([dict(program_id='CS', students=1)], 'no row for'),
            (
                [
                    *[dict(program_id=p, students=1) for p in ('SE', 'CS', 'AI', 'CYBER', 'CIS')],
                    dict(program_id='MATH', students=1),
                ],
                'unknown programs',
            ),
            (
                [dict(program_id=p, students=0) for p in ('SE', 'CS', 'AI', 'CYBER', 'CIS')],
                'at least one student',
            ),
            (
                [dict(program_id=p, students=1) for p in ('SE', 'SE', 'CS', 'AI', 'CYBER', 'CIS')],
                'duplicate program_id',
            ),
        ]:
            with self.subTest(message=message), tempfile.TemporaryDirectory() as directory:
                with using_input(copy_input(directory, with_majors(rows))):
                    with self.assertRaisesRegex(InputError, message):
                        inputs.major_totals()


if __name__ == '__main__':
    unittest.main()
