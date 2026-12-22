"""Which days of a period have exams, and the times an exam can start on them.

Days are numbered as everywhere in massar_data: 1 = Sunday ... 7 = Saturday. A weekday is off
only when the period lists it in weekdays_off; exams.json lists Friday (6) and Saturday (7).
"""

from datetime import date, timedelta

from exam_optimizer.models.exams import Slot
from massar_data.models.contract import ExamProfile

DAY_NAMES = ('', 'الأحد', 'الاثنين', 'الثلاثاء', 'الأربعاء', 'الخميس', 'الجمعة', 'السبت')


def weekday(day: date) -> int:
    """1 = Sunday ... 7 = Saturday."""
    return day.isoweekday() % 7 + 1


def minutes(clock: str) -> int:
    """'09:30' -> 570."""
    return int(clock[:2]) * 60 + int(clock[3:])


def clock(value: int) -> str:
    """570 -> '09:30'."""
    return f'{value // 60:02d}:{value % 60:02d}'


def day_off_reason(period: ExamProfile, day: date) -> str | None:
    """Why ``day`` has no exams, or None when it is an exam day."""
    number = weekday(day)
    if number in period.weekdays_off:
        return f'{DAY_NAMES[number]} is off for the whole period'
    for off in period.dates_off:
        if off.date == day:
            return off.reason
    return None


def every_day(period: ExamProfile) -> list[date]:
    """Every date from the start of the period to its end, both included."""
    return [
        period.start_date + timedelta(days=n) for n in range((period.end_date - period.start_date).days + 1)
    ]


def exam_days(period: ExamProfile) -> list[date]:
    """The days of the period that have exams, in order."""
    return [day for day in every_day(period) if day_off_reason(period, day) is None]


def start_times(period: ExamProfile) -> list[int]:
    """The times an exam can start each day: the profile's start_times, or else from day_start,
    one exam plus a break apart, while the exam is over by day_end."""
    if period.start_times is not None:
        return sorted(minutes(time) for time in period.start_times)
    times, start = [], minutes(period.day_start)
    while start + period.duration_minutes <= minutes(period.day_end):
        times.append(start)
        start += period.duration_minutes + period.break_minutes
    return times


def slots(period: ExamProfile) -> list[Slot]:
    """Every (day, start time) of the period, in order."""
    result = []
    for day in exam_days(period):
        for start in start_times(period):
            result.append(Slot(len(result), day, start, start + period.duration_minutes))
    return result
