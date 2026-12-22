import unittest
from datetime import date

from pydantic import ValidationError

from exam_optimizer.core import calendar
from massar_data.models.contract import ExamProfile, ExamsFile

# 2027-01-10 is a Sunday; the two weeks run to Saturday 2027-01-23.
WEEKS = dict(start_date='2027-01-10', end_date='2027-01-23', duration_minutes=60)


def period(**fields):
    """A 60-minute period with Friday (6) and Saturday (7) off, as in exams.json, unless the fields say otherwise."""
    return ExamProfile.model_validate({**WEEKS, 'weekdays_off': [6, 7], **fields})


class ExamDays(unittest.TestCase):
    def test_sunday_to_thursday_by_default(self):
        days = calendar.exam_days(period())
        self.assertEqual(len(days), 10)
        self.assertEqual({calendar.weekday(day) for day in days}, {1, 2, 3, 4, 5})

    def test_saturday_is_an_exam_day_when_not_listed(self):
        days = calendar.exam_days(period(weekdays_off=[6]))
        self.assertIn(date(2027, 1, 16), days)
        self.assertNotIn(date(2027, 1, 15), days)  # Friday, still listed

    def test_friday_is_off_only_when_listed(self):
        self.assertIn(date(2027, 1, 15), calendar.exam_days(period(weekdays_off=[7])))
        self.assertEqual(
            calendar.day_off_reason(period(), date(2027, 1, 15)), 'الجمعة is off for the whole period'
        )

    def test_weekday_off_for_the_whole_period(self):
        days = calendar.exam_days(period(weekdays_off=[3, 6, 7]))  # every Tuesday, Friday and Saturday
        self.assertEqual(len(days), 8)
        self.assertNotIn(3, {calendar.weekday(day) for day in days})

    def test_single_day_off_with_its_reason(self):
        holiday = period(dates_off=[dict(date='2027-01-12', reason='عطلة رسمية')])
        self.assertNotIn(date(2027, 1, 12), calendar.exam_days(holiday))
        self.assertEqual(calendar.day_off_reason(holiday, date(2027, 1, 12)), 'عطلة رسمية')

    def test_start_times_follow_the_exam_length(self):
        hourly = ['09:00', '10:00', '11:00', '12:00', '13:00', '14:00', '15:00', '16:00']
        self.assertEqual([calendar.clock(t) for t in calendar.start_times(period())], hourly)
        self.assertEqual(
            [calendar.clock(t) for t in calendar.start_times(period(break_minutes=30))],
            ['09:00', '10:30', '12:00', '13:30', '15:00'],
        )
        self.assertEqual(len(calendar.slots(period())), 80)


class PeriodChecks(unittest.TestCase):
    def test_bad_periods_are_refused(self):
        for fields in (
            dict(start_date='2027-01-20', end_date='2027-01-10'),
            dict(dates_off=[dict(date='2027-02-01', reason='x')]),
            dict(dates_off=[dict(date='2027-01-12', reason='x'), dict(date='2027-01-12', reason='y')]),
            dict(weekdays_off=[2, 2]),
            dict(day_start='09:00', day_end='09:30'),
            dict(weekdays_off=[8]),
        ):
            with self.subTest(fields=fields), self.assertRaises(ValidationError):
                ExamProfile.model_validate(dict(WEEKS, **fields))

    def test_start_times_can_be_given(self):
        given = period(start_times=['13:00', '08:30', '10:00'])
        self.assertEqual(
            [calendar.clock(t) for t in calendar.start_times(given)], ['08:30', '10:00', '13:00']
        )
        # 08:30 and 09:00 would overlap: each exam lasts 60 minutes.
        for bad in ([], ['08:30', '08:30'], ['23:30'], ['08:30', '09:00']):
            with self.subTest(start_times=bad), self.assertRaises(ValidationError):
                period(start_times=bad)

    def test_profiles_by_name(self):
        profiles = ExamsFile.model_validate(
            dict(schema_version=1, profiles=dict(midterm=WEEKS, final=dict(WEEKS, duration_minutes=90)))
        ).profiles
        self.assertEqual(list(profiles), ['midterm', 'final'])
        self.assertFalse(profiles['final'].rooms_busy_with_lectures)
        with self.assertRaises(ValidationError):
            ExamsFile.model_validate(dict(schema_version=1, profiles={}))

    def test_exam_length_is_required(self):
        with self.assertRaises(ValidationError):
            ExamProfile.model_validate(dict(start_date='2027-01-10', end_date='2027-01-23'))


if __name__ == '__main__':
    unittest.main()
