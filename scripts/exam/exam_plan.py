"""Plan the exams of one profile in massar_data/input/exams.json.

    .venv/bin/python scripts/exam/exam_plan.py --profile midterm
    .venv/bin/python scripts/exam/exam_plan.py --profile final --seconds 120
    .venv/bin/python scripts/exam/exam_plan.py --profile final --new      # ignore the saved schedule

Each profile (midterm, final...) holds its own settings: dates, days off, exam length, start
times, which exams are on computers, and whether lectures still take rooms. Each course in the
published college timetable gets one exam, sat by the students the confirmed courses gave it.
Computer exams go to labs and paper exams to classrooms; several exams may share a time and a
room. Planning a profile again keeps the times already in its saved schedule wherever the rules
allow, so announced dates do not change; --new plans from scratch. The results go to massar_data/output/exam/<profile>/:
exam_schedule.csv, rooms.csv and students.csv.
"""

import argparse
import math
import sys

from exam_optimizer.adapters import inputs, outputs
from exam_optimizer.core import calendar, checker, rooms
from exam_optimizer.core.availability import free_rooms, seats
from exam_optimizer.core.solver import NoSchedule, solve
from exam_optimizer.core.students import exam_lists
from exam_optimizer.models.exams import Placement
from massar_data import load_limits, usable_cores


def _print_days(name, period) -> None:
    days = calendar.exam_days(period)
    times = ', '.join(calendar.clock(start) for start in calendar.start_times(period))
    print(
        f'Profile {name}: {period.start_date} to {period.end_date}, {len(days)} exam days, '
        f'{period.duration_minutes}-minute exams starting at {times}.'
    )
    weekly = [calendar.DAY_NAMES[number] for number in sorted(period.weekdays_off)]
    if weekly:
        print(f'  off every week: {"، ".join(weekly)}')
    for off in period.dates_off:
        print(f'  off {off.date} ({calendar.DAY_NAMES[calendar.weekday(off.date)]}): {off.reason}')
    if period.rooms_busy_with_lectures:
        print('  rooms with a lecture at that time are not used')


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='Plan the exams of one profile in exams.json.')
    parser.add_argument(
        '--profile', required=True, help='the profile in exams.json, such as midterm or final'
    )
    parser.add_argument(
        '--seconds',
        type=float,
        help='how long the solver may search (default: the exam limit in massar_data/input/limits.json)',
    )
    parser.add_argument(
        '--new', action='store_true', help='plan from scratch instead of keeping the saved exam times'
    )
    args = parser.parse_args(argv)
    if args.seconds is not None and not (math.isfinite(args.seconds) and args.seconds > 0):
        parser.error('--seconds must be more than zero.')
    try:
        limits = load_limits().exam
        period = inputs.profile(args.profile)
        room_list = inputs.rooms()
        lectures = inputs.lectures() if period.rooms_busy_with_lectures else None
        student_courses = inputs.student_courses()
        exam_list = inputs.exams(student_courses, period.computer_exams)
        saved = {} if args.new else outputs.saved_times(args.profile)
        newer = inputs.newer_than_confirmed()
    except (OSError, ValueError, KeyError) as error:  # InputError is a ValueError.
        print(f'Exam planner: {error}', file=sys.stderr)
        return 2
    if newer:
        print(
            f'Exam planner: the confirmed courses are out of date ({newer[0].name} changed after them), so '
            'some students could miss an exam. Run both steps: '
            f'python scripts/exam/run_exam.py --profile {args.profile}',
            file=sys.stderr,
        )
        return 2
    _print_days(args.profile, period)
    lists = exam_lists(student_courses, exam_list)
    slots = calendar.slots(period)
    by_time = {(slot.day.isoformat(), calendar.clock(slot.start)): slot for slot in slots}
    keep = {code: by_time.get(when) for code, when in saved.items()}
    free = free_rooms(slots, room_list, lectures)
    computer = sum(exam.computer for exam in exam_list)
    print(
        f'{len(exam_list)} exams ({computer} on computers), {len(lists)} students, {len(slots)} exam times; '
        f'{seats(room_list, True)} lab seats, {seats(room_list, False)} classroom seats.'
    )
    try:
        solution = solve(
            exam_list,
            slots,
            lists,
            free,
            max_per_day=period.max_exams_per_day,
            keep=keep,
            seconds=args.seconds or limits.time_limit_minutes * 60,
            cores=usable_cores(limits.cores),
            ram_mb=limits.ram_mb,
        )
    except NoSchedule as error:
        print(f'Exam planner: {error}', file=sys.stderr)
        return 1
    placements = rooms.seat([Placement(e, solution.times[e.code]) for e in exam_list], free)
    broken = checker.problems(placements, exam_list, lists, free, period.max_exams_per_day)
    if broken:
        print('Exam planner: the schedule breaks a rule, nothing written:', file=sys.stderr)
        for problem in broken[:20]:
            print(f'  {problem}', file=sys.stderr)
        return 1
    schedule = outputs.write_schedule(args.profile, placements)
    by_room = outputs.write_rooms(args.profile, placements, room_list)
    per_student = outputs.write_students(args.profile, placements, lists)
    quality = 'best possible' if solution.optimal else 'best found within the limits'
    if keep:
        quality += ', keeping the saved times'
    print(f'Two exams on one day: {solution.same_day_students} times ({quality}).')
    kept = sum(exam.code in keep for exam in exam_list) - len(solution.moved)
    if keep:
        print(
            f'Saved schedule: {kept} exams keep their time, {len(solution.moved)} moved (--new plans from scratch).'
        )
        for code in solution.moved:
            print(f'  {code}: was {" ".join(saved[code])}')
    print(f'Schedule: {schedule}')
    print(f'Rooms: {by_room}')
    print(f'Per student: {per_student}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
