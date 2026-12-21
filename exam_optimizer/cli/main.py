"""Plan the midterm or the final exams.

    python -m exam_optimizer.cli.main --type midterm
    python -m exam_optimizer.cli.main --type final --seconds 120

The period (dates, days off, exam length) is in massar_data/input/exams.json. Each course in
the published college timetable gets one exam, sat by the students the timetable check gave
it. The schedule goes to massar_data/output/exam/<type>_schedule.csv and each student's
exams to <type>_students.csv.
"""

import argparse
import sys

from exam_optimizer.adapters import inputs, outputs
from exam_optimizer.core import calendar, checker, rooms
from exam_optimizer.core.solver import NoSchedule, solve
from exam_optimizer.core.students import exam_lists
from exam_optimizer.models.exams import Placement


def _print_days(period) -> None:
    days = calendar.exam_days(period)
    times = ', '.join(calendar.clock(start) for start in calendar.start_times(period))
    print(f'Period {period.start_date} to {period.end_date}: {len(days)} exam days, exams start at {times}.')
    weekly = [calendar.DAY_NAMES[number] for number in sorted(period.weekdays_off)]
    if weekly:
        print(f'  off every week: {"، ".join(weekly)}')
    for off in period.dates_off:
        print(f'  off {off.date} ({calendar.DAY_NAMES[calendar.weekday(off.date)]}): {off.reason}')


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='Plan the midterm or the final exams.')
    parser.add_argument('--type', required=True, choices=('midterm', 'final'), help='which exams to plan')
    parser.add_argument(
        '--seconds', type=float, default=60, help='how long the solver may search (default 60)'
    )
    args = parser.parse_args(argv)
    kind = args.type
    try:
        period = inputs.period(kind)
        room_list = inputs.rooms()
        student_courses = inputs.student_courses()
        exam_list = inputs.exams(student_courses)
    except (OSError, ValueError) as error:  # InputError is a ValueError.
        print(f'Exam planner: {error}', file=sys.stderr)
        return 2
    if inputs.check_is_older_than_timetable():
        print(
            'Warning: the timetable check is older than the published timetable; '
            'run python -m student_optimizer.cli.check for up-to-date students.',
            file=sys.stderr,
        )
    _print_days(period)
    lists = exam_lists(student_courses, exam_list)
    slots = calendar.slots(period)
    seats = sum(room.capacity for room in room_list)
    print(f'{len(exam_list)} {kind} exams, {len(lists)} students, {len(slots)} exam times, {seats} seats.')
    try:
        solution = solve(
            exam_list, slots, lists, max_per_day=period.max_exams_per_day, seats=seats, seconds=args.seconds
        )
    except NoSchedule as error:
        print(f'Exam planner: {error}', file=sys.stderr)
        return 1
    placements = rooms.seat([Placement(e, solution.times[e.code]) for e in exam_list], room_list)
    broken = checker.problems(placements, exam_list, lists, room_list, period.max_exams_per_day)
    if broken:
        print('Exam planner: the schedule breaks a rule, nothing written:', file=sys.stderr)
        for problem in broken[:20]:
            print(f'  {problem}', file=sys.stderr)
        return 1
    schedule = outputs.write_schedule(kind, placements)
    per_student = outputs.write_students(kind, placements, lists)
    quality = 'best possible' if solution.optimal else 'best found in the time given'
    print(f'Two exams on one day: {solution.same_day_students} times ({quality}).')
    print(f'Schedule: {schedule}')
    print(f'Per student: {per_student}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
